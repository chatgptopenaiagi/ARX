"""Local metadata only. Bound file bytes, directory samples and reparse traversal."""

from contextvars import ContextVar
import ctypes
import hashlib
import itertools
import json
import os
import stat
import struct
from pathlib import Path


observation_counts = ContextVar("observation_counts", default=None)


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def local(path):
    value = str(path)
    forbidden = {".ssh", ".aws", ".gnupg", ".secrets", "credentials", "trading"}
    return (
        Path(path).is_absolute()
        and not value.startswith(("\\\\", "//"))
        and not any(
            part.lower() in forbidden or part == ".." for part in Path(path).parts
        )
        and not any(ord(ch) < 32 for ch in value)
        and ":" not in value[2:]
    )


def reparse(path):
    try:
        meta = path.lstat()
        return stat.S_ISLNK(meta.st_mode) or bool(
            getattr(meta, "st_file_attributes", 0) & 1024
        )
    except OSError:
        return False


def path_kind(path):
    try:
        mode = path.stat().st_mode
        return (
            "directory"
            if stat.S_ISDIR(mode)
            else "file"
            if stat.S_ISREG(mode)
            else "other"
        )
    except PermissionError:
        counts = observation_counts.get()
        if counts is not None:
            counts["access_denied_locations"] += 1
        return "denied"
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except OSError:
        return "unknown"


def children(path, maximum=128):
    if not local(path) or reparse(path):
        return []
    try:
        with os.scandir(path) as entries:
            sample = list(itertools.islice(entries, maximum + 1))
        counts = observation_counts.get()
        if counts is not None:
            counts["directories_examined"] += 1
            counts["directory_entries_examined"] += len(sample)
            counts["truncated_directories"] += int(len(sample) > maximum)
        return sorted(
            (Path(e.path) for e in sample[:maximum]), key=lambda p: str(p).casefold()
        )
    except PermissionError:
        counts = observation_counts.get()
        if counts is not None:
            counts["access_denied_locations"] += 1
        return []
    except OSError:
        return []


def read_bytes(path, limit=262144):
    if not local(path) or reparse(path) or not path.is_file():
        raise ValueError("Expected a local regular file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("File exceeds read budget")
    return raw


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def read_json(path, limit=12 * 1024 * 1024):
    try:
        value = json.loads(
            read_bytes(Path(path).absolute(), limit).decode("utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=lambda x: int(x),
        )
    except (RecursionError, UnicodeError) as exc:
        raise ValueError("Invalid JSON encoding or nesting") from exc
    pending = [(value, 0)]
    count = 0
    while pending:
        obj, depth = pending.pop()
        count += 1
        if count > 180000 or depth > 48 or isinstance(obj, str) and len(obj) > 131072:
            raise ValueError("JSON structure exceeds budget")
        if isinstance(obj, (list, dict)):
            pending.extend(
                (x, depth + 1) for x in (obj.values() if isinstance(obj, dict) else obj)
            )
    return value


def architecture(path):
    try:
        with path.open("rb") as stream:
            header = stream.read(64)
            if header[:2] != b"MZ" or len(header) < 64:
                return None
            offset = struct.unpack_from("<I", header, 60)[0]
            if offset > 1024 * 1024:
                return None
            stream.seek(offset)
            pe = stream.read(6)
            if pe[:4] == b"PE\0\0" and len(pe) == 6:
                return {0x8664: "x64", 0x14C: "x86", 0xAA64: "arm64"}.get(
                    int.from_bytes(pe[4:], "little")
                )
    except OSError:
        pass
    return None


def file_version(path):
    """Read the Windows version resource as data, without loading provider code."""
    if (
        os.name != "nt"
        or path.suffix.casefold() not in (".exe", ".dll")
        or reparse(path)
    ):
        return None
    import re

    lib = ctypes.windll.version
    size = lib.GetFileVersionInfoSizeW(str(path), None)
    if not 0 < size <= 1024 * 1024:
        return None
    buf = ctypes.create_string_buffer(size)
    if not lib.GetFileVersionInfoW(str(path), 0, size, buf):
        return None
    addr = ctypes.c_void_p()
    length = ctypes.c_uint()

    def query(field):
        return (
            lib.VerQueryValueW(buf, field, ctypes.byref(addr), ctypes.byref(length))
            and addr.value
            and length.value
        )

    if query("\\VarFileInfo\\Translation") and length.value >= 4:
        language, codepage = struct.unpack("<HH", ctypes.string_at(addr, 4))
        for key in ("FileVersion", "ProductVersion"):
            if query(f"\\StringFileInfo\\{language:04x}{codepage:04x}\\{key}"):
                value = (
                    ctypes.wstring_at(addr, min(length.value, 128))
                    .split("\0", 1)[0]
                    .strip()
                )
                if re.fullmatch(r"[0-9][0-9a-zA-Z.+_-]{0,64}", value):
                    return value
    return None
