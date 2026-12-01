"""Observe files in explicit Windows search contexts without starting providers."""

import ctypes
import getpass
import os
import platform
import re
import struct
import subprocess
from pathlib import Path

from arx.core.subprocess import run_bounded
from arx.machine.windows import _is_app_execution_alias, discover_msvc
from .catalog import COMMANDS, CREATIVE, IDS, PACKAGES
from .files import (
    path_kind,
    architecture,
    file_version,
    children,
    fingerprint,
    local,
    read_bytes,
    read_json,
    reparse,
)

CONTEXT_KEYS = (
    "USERPROFILE",
    "RUSTUP_HOME",
    "CARGO_HOME",
    "JAVA_HOME",
    "ANDROID_HOME",
    "ANDROID_SDK_ROOT",
    "CUDA_PATH",
    "VIRTUAL_ENV",
    "CONDA_PREFIX",
    "VCToolsInstallDir",
    "WindowsSdkDir",
    "GRADLE_HOME",
    "TEMP",
)
VERSION = re.compile(r"(?<!\d)(\d+(?:\.\d+){1,3}(?:(?:a|b|rc)\d+)?)")
EXT = (".exe", ".com", ".cmd", ".bat") if os.name == "nt" else ("",)


def context():
    identity = getpass.getuser()
    if os.name == "nt":
        length = ctypes.c_ulong(512)
        name = ctypes.create_unicode_buffer(length.value)
        if ctypes.windll.secur32.GetUserNameExW(2, name, ctypes.byref(length)):
            identity = name.value
    env = {
        k: os.environ[k]
        for k in CONTEXT_KEYS
        if os.environ.get(k) and local(os.environ[k])
    }
    entries = [p.strip('"') for p in os.get_exec_path() if local(p.strip('"'))][:128]
    machine = fingerprint([platform.node().casefold(), platform.machine()])
    data = dict(
        machine_id=machine,
        identity_id=fingerprint([machine, identity.casefold()]),
        os_architecture=os.getenv("PROCESSOR_ARCHITEW6432") or platform.machine(),
        process_bits=struct.calcsize("P") * 8,
        cwd=os.getcwd(),
        environment=env,
        path=entries,
    )
    data["effective_administrator"] = (
        bool(ctypes.windll.shell32.IsUserAnAdmin()) if os.name == "nt" else None
    )
    home = Path(
        env.get("RUSTUP_HOME", Path(env.get("USERPROFILE", Path.home())) / ".rustup")
    )
    data["rustup_home_access"] = "UNKNOWN"
    if local(home):
        try:
            with os.scandir(home) as entries:
                next(entries, None)
            data["rustup_home_access"] = "READABLE"
        except PermissionError:
            data["rustup_home_access"] = "ACCESS_DENIED"
        except FileNotFoundError:
            data["rustup_home_access"] = "NOT_FOUND_IN_SCOPE"
        except NotADirectoryError:
            data["rustup_home_access"] = "NOT_A_DIRECTORY"
        except OSError:
            pass
    data["id"] = fingerprint(data)
    return data


def record(identifier):
    return dict(
        id=identifier,
        presence="NOT_FOUND_IN_SCOPE",
        resolution="UNKNOWN",
        execution_health="NOT_TESTED",
        compatibility="UNKNOWN",
        verification="NOT_TESTED",
        project_relevance="UNKNOWN",
        resource_feasibility="UNKNOWN",
        version=None,
        architecture=None,
        path=None,
        locations=[],
        evidence=[],
    )


def version_probe(provider, runner=subprocess.run):
    """Explicit opt-in. Only compiled Rust proxy version operations, no shell or scripts."""
    if provider["id"] not in ("rustc", "cargo", "rustup") or not provider["path"]:
        raise ValueError("Verification requires a discovered Rust executable")
    path = Path(provider["path"])
    if provider["resolution"] == "ALIAS" or path.suffix.lower() != ".exe":
        raise ValueError("Expected a native executable")
    try:
        result = run_bounded(
            [str(path), "--version"], timeout=5, limit=2048, runner=runner
        )
        output = result["stdout"] + "\n" + result["stderr"]
        health = "HEALTHY" if result["returncode"] == 0 else "PROBE_FAILED"
        reason = "version command completed" if health == "HEALTHY" else "nonzero exit"
        if "os error 183" in output.lower():
            reason = "Rustup home initialization failed (Windows error 183)"
        elif "access is denied" in output.lower():
            health, reason = "ACCESS_DENIED", "Access denied"
        elif "toolchain" in output.lower() and health != "HEALTHY":
            reason = "Rustup could not select or initialize the toolchain"
        match = VERSION.search(output) if health == "HEALTHY" else None
        if match:
            provider["version"] = match[1]
        evidence = {
            "method": "explicit version probe",
            "exit": result["returncode"],
            "detail": reason,
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        health = (
            "TIMEOUT"
            if isinstance(exc, subprocess.TimeoutExpired)
            else "ACCESS_DENIED"
            if isinstance(exc, PermissionError)
            else "PROBE_FAILED"
        )
        evidence = {"method": "explicit version probe", "detail": type(exc).__name__}
    provider["execution_health"] = health
    provider["evidence"].append(evidence)
    return provider


def python_registry():
    if os.name != "nt":
        return []
    import winreg

    paths = []

    def subkeys(key):
        for i in range(min(48, winreg.QueryInfoKey(key)[0])):
            yield winreg.EnumKey(key, i)

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                    hive, "Software\\Python", 0, winreg.KEY_READ | view
                ) as root:
                    for company in subkeys(root):
                        with winreg.OpenKey(root, company) as vendor:
                            for tag in subkeys(vendor):
                                try:
                                    with winreg.OpenKey(
                                        vendor, tag + "\\InstallPath"
                                    ) as install:
                                        try:
                                            value = winreg.QueryValueEx(
                                                install, "ExecutablePath"
                                            )[0]
                                        except OSError:
                                            value = str(
                                                Path(winreg.QueryValue(install, None))
                                                / "python.exe"
                                            )
                                        if local(value):
                                            paths.append(Path(value))
                                except OSError:
                                    continue
            except OSError:
                continue
    return paths


def python_metadata(exe, targeted=()):
    alias = _is_app_execution_alias(str(exe))
    root = exe.parent.parent if exe.parent.name.lower() == "scripts" else exe.parent
    version = None
    # pythonXY[t].dll is an ABI-family observation, not a patch-version probe.
    dlls = [
        p.name.lower()
        for p in children(root, 512)
        if re.fullmatch(r"python3\d{1,2}t?\.dll", p.name, re.I)
    ]
    abi = dlls[0][6:-4] if len(dlls) == 1 else None
    if abi:
        version = "3." + abi[1:].rstrip("t")
    version = (file_version(exe) if not alias else None) or version
    cfg = root / "pyvenv.cfg"
    if path_kind(cfg) == "file":
        try:
            match = re.search(
                r"(?im)^version\s*=\s*([0-9.abrc]+)\s*$",
                read_bytes(cfg, 16384).decode("utf8"),
            )
            if match:
                version = match[1]
        except (OSError, ValueError):
            pass
    site = root / "Lib/site-packages"
    packages = []
    for path in children(site, 4096):
        if reparse(path) or not path.name.lower().endswith(".dist-info"):
            continue
        name, sep, ver = path.name[:-10].partition("-")
        name = name.lower().replace("_", "-")
        if (
            sep
            and name in PACKAGES.union(targeted)
            and re.fullmatch(r"[\w.+!-]{1,64}", ver)
        ):
            packages.append(
                {
                    "name": name,
                    "version": ver,
                    "evidence": "dist-info directory",
                    "import_health": "NOT_TESTED",
                    "workload_verification": "NOT_TESTED",
                }
            )
    return dict(
        path=str(exe),
        kind="ALIAS"
        if alias
        else "VIRTUAL_ENV"
        if (path_kind(cfg) == "file")
        else "CONDA"
        if (path_kind((root / "conda-meta")) == "directory")
        else "EMBEDDED"
        if any(p.suffix == "._pth" for p in children(root))
        else "INTERPRETER",
        architecture=None if alias else architecture(exe),
        version=version,
        abi=abi,
        packages=packages,
        metadata_scope=str(site),
        execution_health="NOT_TESTED",
        limitations=[
            "Metadata limited to this prefix. Inherited and user sites require separate observation."
        ],
    )


def inventory(
    ctx, project=None, roots=(), creative_manifest=None, scope="standard", targeted=()
):
    rows = {i: record(i) for i in IDS + ["android-sdk"]}
    metrics = {"locations_examined": 0, "provider_probes": 0, "probe_timeouts": 0}
    seen = {}

    def add(i, path, source, on_path=False):
        if not local(path):
            return
        key = str(path).casefold()
        if key not in seen:
            metrics["locations_examined"] += 1
            try:
                kind = path_kind(path)
                seen[key] = (
                    None
                    if kind in ("denied", "unknown")
                    else kind == "file" or _is_app_execution_alias(str(path))
                )
            except OSError:
                seen[key] = None
        row = rows[i]
        if seen[key] is None:
            if not row["path"]:
                row["presence"] = "UNKNOWN"
            return
        if not seen[key] or any(x["path"].casefold() == key for x in row["locations"]):
            return
        alias = _is_app_execution_alias(str(path))
        profile = Path(ctx["environment"].get("USERPROFILE", Path.home()))
        if project and path.is_relative_to(project):
            installation = "PROJECT_LOCAL"
        elif any(
            path.is_relative_to(Path(ctx["environment"][key]))
            for key in ("VIRTUAL_ENV", "CONDA_PREFIX")
            if key in ctx["environment"]
        ):
            installation = (
                "VIRTUAL_ENV"
                if "VIRTUAL_ENV" in ctx["environment"]
                and path.is_relative_to(Path(ctx["environment"]["VIRTUAL_ENV"]))
                else "CONDA"
            )
        elif path.is_relative_to(profile):
            installation = "USER"
        elif "users" in {p.lower() for p in path.parts}:
            installation = "CROSS_PROFILE"
        elif "portable" in {p.lower() for p in path.parts}:
            installation = "PORTABLE"
        elif any(part.lower().startswith("program files") for part in path.parts):
            installation = "SYSTEM"
        else:
            installation = "UNKNOWN"
        location = dict(
            path=str(path),
            source=source,
            installation=installation,
            on_path=on_path,
            reparse=reparse(path),
            alias=alias,
            version=None if alias else file_version(path),
            architecture=None if alias else architecture(path),
        )
        try:
            tag = getattr(path.lstat(), "st_reparse_tag", None)
            location["link_type"] = {
                0x8000001B: "AppExecLink",
                0xA000000C: "symbolic link",
                0xA0000003: "mount point or junction",
            }.get(tag)
        except OSError:
            location["link_type"] = None
        row["locations"].append(location)
        row.update(presence="PRESENT", verification="OBSERVED")
        if not row["path"]:
            row.update(
                path=str(path),
                version=location["version"],
                architecture=location["architecture"],
                resolution="ALIAS"
                if alias
                else "RESOLVED"
                if on_path
                else "NOT_ON_PATH",
            )
        if len(row["locations"]) > 1:
            row["resolution"] = "MULTIPLE_PROVIDERS"

    paths = list(dict.fromkeys(Path(p) for p in ctx["path"] if local(p)))
    # Directory lookup avoids thousands of duplicate filesystem opens on long PATHs.
    names = {}
    for i in IDS:
        for name in COMMANDS.get(i, (i,)):
            for ext in EXT:
                names.setdefault((name + ext).lower(), []).append(i)

    def observe_dir(folder, source):
        for p in children(folder, 8192):
            for ident in names.get(p.name.lower(), ()):
                add(ident, p, source, source == "PATH")

    for directory in paths:
        observe_dir(directory, "PATH")
    env = ctx["environment"]
    profile = Path(env.get("USERPROFILE", Path.home()))
    localapp = Path(os.environ.get("LOCALAPPDATA", profile / "AppData/Local"))
    pf = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    cargo = Path(env.get("CARGO_HOME", profile / ".cargo"))
    for folder in [
        cargo / "bin",
        pf / "Git/cmd",
        pf / "dotnet",
        pf / "nodejs",
        pf / "Go/bin",
        pf / "LLVM/bin",
        localapp / "Microsoft/WindowsApps",
    ]:
        observe_dir(folder, "recognized installation")
    for key in ("JAVA_HOME", "GRADLE_HOME", "CUDA_PATH"):
        if key in env:
            observe_dir(Path(env[key]) / "bin", key)
    msvc = discover_msvc()
    for item in msvc["providers"]:
        add("cl", Path(item["compiler_path"]), "Visual Studio toolset")
        install = Path(item["installation_root"])
        for i, rel in (
            ("msbuild", "MSBuild/Current/Bin/MSBuild.exe"),
            (
                "cmake",
                "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe",
            ),
            ("ninja", "Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja/ninja.exe"),
        ):
            add(i, install / rel, "Visual Studio")
    for folder in children(pf / "MySQL") + [
        p for p in children(pf) if p.name.lower().startswith("mariadb")
    ]:
        observe_dir(folder / "bin", "database installation")
    for r in children(pf / "PostgreSQL"):
        observe_dir(r / "bin", "PostgreSQL installation")
    sdks = dict.fromkeys(
        [Path(env[k]) for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT") if k in env]
        + [localapp / "Android/Sdk"]
        + [p for p in roots if (path_kind((p / "platforms")) == "directory")]
    )
    android = []
    for sdk in sdks:
        if not (path_kind(sdk) == "directory") or not any(
            (path_kind((sdk / d)) == "directory")
            for d in ("platforms", "platform-tools", "build-tools", "ndk")
        ):
            continue
        item = {
            "root": str(sdk),
            "selected_by": [
                k
                for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT")
                if env.get(k) and Path(env[k]) == sdk
            ],
        }
        for name in ("platforms", "build-tools", "ndk", "system-images"):
            item[name] = [
                p.name for p in children(sdk / name) if (path_kind(p) == "directory")
            ]
        android.append(item)
        for folder in [
            sdk / "platform-tools",
            sdk / "emulator",
            *children(sdk / "build-tools"),
            *(p / "bin" for p in children(sdk / "cmdline-tools")),
        ]:
            observe_dir(folder, "Android SDK")
    if android:
        rows["android-sdk"].update(
            presence="PRESENT",
            verification="OBSERVED",
            path=android[0]["root"],
            evidence=[{"method": "SDK component directories"}],
        )
    for folder in [
        pf / "Inkscape/bin",
        pf / "Graphviz/bin",
        pf / "LibreOffice/program",
        pf / "Krita (x64)/bin",
        pf / "FontForgeBuilds/bin",
        pf / "Android/Android Studio/jbr/bin",
        *(p / "bin" for p in children(pf / "Java")),
        *(p / "bin" for p in children(pf / "Android/openjdk")),
        *(p for p in children(pf / "Blender Foundation")),
    ]:
        observe_dir(folder, "recognized installation")
    for path in python_registry():
        add("python", path, "PEP 514 registry")
    if scope == "deep":
        for env_root in [
            profile / ".conda/envs",
            profile / "anaconda3/envs",
            profile / "miniconda3/envs",
        ]:
            for directory in children(env_root, 32):
                add("python", directory / "python.exe", "Conda environment")
    for directory in children(localapp / "Programs/Python"):
        add("python", directory / "python.exe", "per-user installation")
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        if key in env:
            for rel in ("Scripts/python.exe", "python.exe"):
                add("python", Path(env[key]) / rel, key)
    if project:
        for rel in (
            ".venv/Scripts/python.exe",
            "venv/Scripts/python.exe",
            "python/python.exe",
        ):
            add("python", project / rel, "project local")
        for rel in ("gradlew.bat", "android/gradlew.bat"):
            add("gradlew", project / rel, "project wrapper")
        for i, pkg in (("axe", "axe-core"), ("playwright", "playwright")):
            add(
                i,
                project / "node_modules" / pkg / "package.json",
                "Node package metadata",
            )
    for root in roots:
        for sub in children(root, 128):
            add("python", sub / "Scripts/python.exe", "explicit environment root")
            add("python", sub / "python.exe", "explicit environment root")
        for folder in (root, root / "bin", root / "Scripts"):
            observe_dir(folder, "explicit root")
    historical = []
    if creative_manifest:
        data = read_json(creative_manifest, 1024 * 1024)
        if not isinstance(data, list) or len(data) > 128:
            raise ValueError("Invalid creative provider inventory")
        for item in data:
            if not isinstance(item, dict) or item.get("id") not in CREATIVE:
                continue
            ident = item["id"]
            p = Path(str(item.get("path", "")))
            if not local(p) or p.suffix.lower() not in (".exe", ".com", ".bat", ".cmd"):
                raise ValueError("Invalid creative provider type")
            if not local(p):
                raise ValueError("Invalid local creative provider path")
            historical.append(
                {
                    "provider": ident,
                    "verification": "HISTORICALLY_VERIFIED"
                    if item.get("status") == "VERIFIED"
                    else "NOT_TESTED",
                    "source": "supplied ISF creative manifest",
                    "version": item.get("version")
                    if VERSION.fullmatch(str(item.get("version")))
                    else None,
                }
            )
            if p.name.lower() == "python.exe":
                add("python", p, "explicit creative runtime")
            elif p.name.lower() == "node.exe" and ident in ("axe", "mermaid"):
                package_root = Path(str(item.get("installation_path", "")))
                if local(package_root):
                    marker = package_root / "package.json"
                    if path_kind(marker) == "file":
                        meta = read_json(marker, 262144)
                        if (
                            isinstance(meta, dict)
                            and meta.get("name")
                            == {
                                "axe": "axe-core",
                                "mermaid": "@mermaid-js/mermaid-cli",
                            }[ident]
                        ):
                            add(ident, marker, "Node package metadata")
            elif p.name.lower() != "node.exe":
                add(ident, p, "explicit creative inventory")
    pyenvs = []
    if scope != "quick":
        for location in rows["python"]["locations"][:32]:
            runtime = python_metadata(Path(location["path"]), targeted)
            pyenvs.append(runtime)
            for pkg in runtime["packages"]:
                ident = {
                    "opencv-python": "opencv",
                    "opencv-python-headless": "opencv",
                }.get(pkg["name"], pkg["name"])
                if ident in rows:
                    row = rows[ident]
                    row["evidence"].append(
                        {
                            "method": "interpreter package metadata",
                            "interpreter": runtime["path"],
                            "version": pkg["version"],
                        }
                    )
                    if row["presence"] != "PRESENT":
                        row.update(presence="PRESENT", verification="OBSERVED")
    rusthome = Path(env.get("RUSTUP_HOME", profile / ".rustup"))
    targets = []
    for toolchain in children(rusthome / "toolchains", 16):
        for target in children(toolchain / "lib/rustlib", 64):
            if re.fullmatch(r"[a-z0-9_]+-[a-z0-9_-]+", target.name) and (
                path_kind((target / "lib")) == "directory"
            ):
                targets.append(
                    dict(
                        toolchain=toolchain.name,
                        target=target.name,
                        presence="PRESENT",
                        physical_runtime="NOT_TESTED",
                    )
                )
    return (
        rows,
        pyenvs,
        msvc,
        {
            "sdks": android,
            "rust_targets": targets,
            "adb_server": "NOT_TESTED",
            "physical_runtime": "NOT_TESTED",
        },
        historical,
        metrics,
    )
