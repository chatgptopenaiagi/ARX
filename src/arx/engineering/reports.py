"""Versioned import, migration, scope-aware comparison and explicit file exports."""

import csv
import html
import io
import json
import os
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath

from .catalog import GROUPS, IDS, STATES, TARGETS
from .engine import SCHEMA
from .files import fingerprint, read_json
from .providers import record

HASH = re.compile(r"[0-9a-f]{64}")
NUM_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){0,4}(?:(?:a|b|rc)[0-9]+)?")
ALIASES = {
    "rust": "rustc",
    "cuda": "nvcc",
    "nvidia_smi": "nvidia-smi",
    "powershell": "pwsh",
    "github_cli": "gh",
    "maven": "mvn",
}
DICTS = {
    "machine",
    "process_context",
    "providers",
    "capabilities",
    "native_toolchains",
    "gpu_compute",
    "android",
    "databases",
    "creative_tools",
    "resources",
}
LISTS = {
    "python_environments",
    "compatibility",
    "contradictions",
    "production_preflight",
    "recommendations",
    "evidence",
    "limitations",
}


def validate(report):
    if not isinstance(report, dict) or report.get("schema_version") != SCHEMA:
        raise ValueError("Unsupported engineering report schema")
    for key in ["scanner", "observation", *DICTS]:
        if not isinstance(report.get(key), dict):
            raise ValueError("Expected object: " + key)
    for key in LISTS:
        if not isinstance(report.get(key), list):
            raise ValueError("Expected array: " + key)
    for key in ["project", "historical_comparison"]:
        if (
            key not in report
            or report[key] is not None
            and not isinstance(report[key], dict)
        ):
            raise ValueError("Invalid report section: " + key)
    if report["scanner"].get("name") != "ARX" or not isinstance(
        report["scanner"].get("version"), str
    ):
        raise ValueError("Invalid scanner identity")
    if "generated_at" not in report:
        raise ValueError("Missing observation time")
    if report["generated_at"] is not None:
        if not isinstance(report["generated_at"], str):
            raise ValueError("Invalid observation time")
        datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
    for i, r in report["providers"].items():
        if (
            i not in IDS + ["android-sdk"]
            or not isinstance(r, dict)
            or r.get("id") != i
        ):
            raise ValueError("Invalid provider identifier")
        if any(r.get(k) not in choices.split() for k, choices in STATES.items()):
            raise ValueError("Invalid provider dimensions")
        for key in ["locations", "evidence"]:
            if not isinstance(r.get(key), list) or not all(
                isinstance(v, dict) for v in r[key]
            ):
                raise ValueError("Invalid provider evidence")
        for key in ["version", "path", "architecture"]:
            if key not in r:
                raise ValueError("Missing provider field: " + key)
            if r.get(key) is not None and not isinstance(r[key], str):
                raise ValueError("Invalid provider " + key)
        if r.get("version") and not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9._+!-]{0,80}", r["version"]
        ):
            raise ValueError("Invalid version syntax")
        for p in [r.get("path"), *(v.get("path") for v in r["locations"])]:
            if p is None:
                continue
            if (
                not isinstance(p, str)
                or not p
                or "\x00" in p
                or ".." in PureWindowsPath(p).parts
                or p.startswith(("\\\\", "//"))
                or ":" in p[2:]
            ):
                raise ValueError("Unsafe provider path")
    for key in (
        "python_environments",
        "compatibility",
        "contradictions",
        "production_preflight",
        "evidence",
    ):
        if not all(isinstance(x, dict) for x in report[key]):
            raise ValueError("Invalid records in " + key)
    for runtime in report["python_environments"]:
        packages = runtime.get("packages", [])
        if not isinstance(packages, list) or not all(
            isinstance(p, dict)
            and isinstance(p.get("name"), str)
            and isinstance(p.get("version"), str)
            for p in packages
        ):
            raise ValueError("Invalid interpreter package metadata")
    for key in ("languages", "targets"):
        values = (report["project"] or {}).get(key, [])
        if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
            raise ValueError("Invalid project metadata")
    for issue in report["contradictions"]:
        if not isinstance(issue.get("id"), str):
            raise ValueError("Invalid contradiction identifier")
    return report


def legacy(obj):
    if not isinstance(obj, dict):
        raise ValueError("Expected report object")
    if (
        obj.get("schema_version") not in ("0.1", "0.2")
        or not isinstance(obj.get("scanner") or obj.get("producer"), dict)
        or (obj.get("scanner") or obj.get("producer")).get("name") != "ARX"
    ):
        raise ValueError("Unrecognized legacy ARX report")
    machine = obj.get("machine") or obj.get("host") or {}
    if not isinstance(machine, dict):
        raise ValueError("Invalid legacy machine")
    tools = machine.get("tools", obj.get("tools", {}))
    if not isinstance(tools, dict):
        raise ValueError("Invalid legacy tool inventory")
    scanner = obj.get("scanner") or obj["producer"]
    result = {k: {} for k in DICTS}
    result.update({k: [] for k in LISTS})
    result.update(
        schema_version=SCHEMA,
        scanner=scanner,
        generated_at=obj.get("generated_at"),
        observation={"scope": "legacy", "detector_version": scanner.get("version")},
        machine=machine,
        project=obj.get("project"),
        historical_comparison=None,
        limitations=[
            "Legacy observations lack independent health and comparable scope. Original file retained."
        ],
        gpu_compute=machine.get("gpu_compute") or {},
        python_environments=obj.get(
            "python_installations", machine.get("python_installations", [])
        ),
    )
    result["legacy_sections"] = {
        k: obj[k]
        for k in ("software", "compatibility", "project_preflight", "capabilities")
        if k in obj
    }
    for old, data in tools.items():
        i = ALIASES.get(old, old)
        if i not in IDS:
            continue
        if not isinstance(data, dict):
            raise ValueError("Invalid legacy provider")
        r = record(i)
        r.update(path=data.get("path"), version=data.get("version"), presence="UNKNOWN")
        if r["path"] or data.get("detected") is True:
            r.update(presence="PRESENT", verification="OBSERVED")
        evidence = data.get("evidence", [])
        if not isinstance(evidence, list):
            raise ValueError("Invalid legacy evidence")
        r["evidence"] = evidence
        diagnostic = json.dumps([evidence, data.get("notes")])
        if r["path"]:
            if re.search(r"access is denied|PermissionError", diagnostic, re.I):
                r.update(execution_health="ACCESS_DENIED", version=None)
            elif re.search(r"TimeoutExpired|timed out", diagnostic, re.I):
                r.update(execution_health="TIMEOUT", version=None)
            elif re.search(r"os error 183|exit [1-9]|probe failed", diagnostic, re.I):
                r.update(execution_health="PROBE_FAILED", version=None)
            elif (
                data.get("detected") is True
                and data.get("version")
                and any(
                    isinstance(e, dict) and e.get("method") == "safe version probe"
                    for e in evidence
                )
            ):
                r["execution_health"] = "HEALTHY"
        result["providers"][i] = r
    return validate(result)


def load(path):
    data = read_json(path)
    return (
        validate(data)
        if isinstance(data, dict) and data.get("schema_version") == SCHEMA
        else legacy(data)
    )


def compare(old, new):
    a, b = old["observation"], new["observation"]
    comparable = all(
        x is not None and x == y
        for x, y in [
            (a.get("coverage_id"), b.get("coverage_id")),
            (a.get("detector_version"), b.get("detector_version")),
            (old["process_context"].get("id"), new["process_context"].get("id")),
        ]
    )
    changes = []
    for i in sorted(old["providers"].keys() | new["providers"].keys()):
        before, after = old["providers"].get(i, {}), new["providers"].get(i, {})
        for key in ("presence", "path", "version", "execution_health", "verification"):
            x, y = before.get(key), after.get(key)
            if x == y:
                continue
            kind = "changed"
            if key == "presence":
                kind = (
                    "newly_observed"
                    if y == "PRESENT"
                    else "no_longer_observed_in_scope"
                    if comparable and y == "NOT_FOUND_IN_SCOPE"
                    else "coverage_or_context_difference"
                )
            elif key == "verification" and x == "FUNCTIONALLY_VERIFIED":
                kind = "reverify_previous_workload"
            changes.append(dict(provider=i, field=key, before=x, after=y, kind=kind))
    old_issues = {r.get("id") for r in old["contradictions"] if r.get("id")}
    new_issues = {r.get("id") for r in new["contradictions"] if r.get("id")}
    facts = []
    for key in ("os", "cpu", "gpu"):
        if old["machine"].get(key) != new["machine"].get(key):
            facts.append(key)
    return dict(
        comparable=comparable,
        context_changed=old["process_context"].get("id")
        != new["process_context"].get("id"),
        coverage_changed=a.get("coverage_id") != b.get("coverage_id"),
        provider_changes=changes,
        hardware_changed=facts,
        resource_snapshots=[
            r["resources"].get("workspace_free_bytes") for r in (old, new)
        ],
        new_contradictions=sorted(new_issues - old_issues),
        previously_observed_only=sorted(old_issues - new_issues),
        limitations=[
            "An omitted observation cannot prove removal. Free capacity fluctuates."
        ],
    )


def public(report):
    """Construct a closed projection. Never copy free text, imported paths or identifiers."""
    validate(report)
    safe = {k: {} for k in DICTS}
    safe.update({k: [] for k in LISTS})
    obs = report["observation"]
    version = report["scanner"]["version"]
    safe.update(
        schema_version=SCHEMA,
        scanner={
            "name": "ARX",
            "version": version if NUM_VERSION.fullmatch(version) else "unknown",
        },
        generated_at=datetime.fromisoformat(
            report["generated_at"].replace("Z", "+00:00")
        ).isoformat()
        if report["generated_at"]
        else None,
        observation={
            "scope": obs.get("scope")
            if obs.get("scope") in ("quick", "standard", "deep", "project", "legacy")
            else "unknown",
            "public_safe": True,
        },
        project=None,
        historical_comparison=None,
        limitations=[
            "Public projection omits private paths, raw evidence and free text."
        ],
    )
    for k in ("id", "machine_id"):
        v = report["process_context"].get(k)
        if isinstance(v, str) and HASH.fullmatch(v):
            safe["process_context"][k] = v
    for i, row in report["providers"].items():
        r = record(i)
        r.update({k: row[k] for k in STATES})
        if row.get("architecture") in ("x64", "x86", "arm64"):
            r["architecture"] = row["architecture"]
        if NUM_VERSION.fullmatch(row.get("version") or ""):
            r["version"] = row["version"]
        safe["providers"][i] = r
    for name, ids in GROUPS.items():
        safe["capabilities"][name] = {
            "observed_providers": [
                i
                for i in ids.split()
                if safe["providers"].get(i, {}).get("presence") == "PRESENT"
            ]
        }
    for r in report["production_preflight"]:
        if (
            r.get("target") in TARGETS
            and r.get("status")
            in "READY READY_WITH_CONTEXT CONSTRAINED BLOCKED UNKNOWN NOT_REQUIRED".split()
        ):
            safe["production_preflight"].append(
                {"target": r["target"], "status": r["status"]}
            )
    # Extract only typed measurements and controlled vocabulary from imported reports.
    for field in ("total_bytes", "available_bytes"):
        value = (
            report["resources"].get("memory", {}).get(field)
            if isinstance(report["resources"].get("memory"), dict)
            else None
        )
        if type(value) is int and value >= 0:
            safe["resources"].setdefault("memory", {})[field] = value
    for runtime in report["python_environments"]:
        from .catalog import PACKAGES

        safe["python_environments"].append(
            {
                "kind": runtime.get("kind")
                if runtime.get("kind")
                in ("INTERPRETER", "CONDA", "VIRTUAL_ENV", "ALIAS", "EMBEDDED")
                else "UNKNOWN",
                "architecture": runtime.get("architecture")
                if runtime.get("architecture") in ("x64", "x86", "arm64")
                else None,
                "version": runtime.get("version")
                if NUM_VERSION.fullmatch(str(runtime.get("version")))
                else None,
                "packages": [
                    {"name": p["name"], "version": p["version"]}
                    for p in runtime.get("packages", [])
                    if isinstance(p, dict)
                    and p.get("name") in PACKAGES
                    and NUM_VERSION.fullmatch(str(p.get("version")))
                ],
            }
        )
    if report["project"]:
        from .projects import FORMATS

        langs = {x[0] for x in FORMATS.values()}
        safe["project"] = {
            "languages": [
                x for x in report["project"].get("languages", []) if x in langs
            ],
            "targets": [
                x for x in report["project"].get("targets", []) if x in TARGETS
            ],
        }
    known_issues = {
        "cl.context",
        "GPU_VRAM_SOURCE_DISAGREEMENT",
        "CUDA_HOST_COMPILER_CONTEXT_UNRESOLVED",
        "driver_without_toolkit",
        "cuda_path_nvcc_mismatch",
        "windows_gpu_not_visible_to_nvidia_smi",
    }
    for issue in report["contradictions"]:
        if issue.get("id") in known_issues | {i + ".execution" for i in IDS}:
            safe["contradictions"].append({"id": issue["id"]})
    return safe


def isf_export(report):
    safe = public(report)
    records = []
    for i, r in sorted(safe["providers"].items()):
        records.append(
            dict(
                provider_id=i,
                capabilities=[k for k, v in GROUPS.items() if i in v.split()],
                **{k: r[k] for k in STATES},
                version=r["version"],
                architecture=r["architecture"],
            )
        )
    return {
        "schema_version": "arx-isf/1",
        "context_id": safe["process_context"].get("id"),
        "report_fingerprint": fingerprint(report),
        "observed_at": safe["generated_at"],
        "provenance": "ARX structured provider observation",
        "limitations": ["Scope and process context constrain observations."],
        "records": records,
    }


def validate_isf(obj):
    if (
        not isinstance(obj, dict)
        or set(obj)
        != {
            "schema_version",
            "context_id",
            "report_fingerprint",
            "observed_at",
            "provenance",
            "limitations",
            "records",
        }
        or obj["schema_version"] != "arx-isf/1"
    ):
        raise ValueError("Unsupported ISF observation")
    if (
        not HASH.fullmatch(str(obj["report_fingerprint"]))
        or obj["context_id"] is not None
        and not HASH.fullmatch(str(obj["context_id"]))
    ):
        raise ValueError("Invalid fingerprint")
    if obj["observed_at"] is not None:
        datetime.fromisoformat(str(obj["observed_at"]).replace("Z", "+00:00"))
    if obj["provenance"] != "ARX structured provider observation" or obj[
        "limitations"
    ] != ["Scope and process context constrain observations."]:
        raise ValueError("Invalid provenance")
    if not isinstance(obj["records"], list) or len(obj["records"]) > len(IDS) + 1:
        raise ValueError("Invalid records")
    seen = set()
    for r in obj["records"]:
        if not isinstance(r, dict) or set(r) != {
            "provider_id",
            "capabilities",
            "version",
            "architecture",
            *STATES,
        }:
            raise ValueError("Invalid observation fields")
        i = r["provider_id"]
        if i not in IDS + ["android-sdk"] or i in seen:
            raise ValueError("Invalid or duplicate provider")
        seen.add(i)
        if r["capabilities"] != [k for k, v in GROUPS.items() if i in v.split()] or any(
            r[k] not in choices.split() for k, choices in STATES.items()
        ):
            raise ValueError("Invalid provider state or capability")
        if (
            r["architecture"] not in (None, "x64", "x86", "arm64")
            or r["version"] is not None
            and not NUM_VERSION.fullmatch(str(r["version"]))
        ):
            raise ValueError("Invalid version or architecture")
    return obj


def writer_batch(path):
    """Dry run for the external validated ISF writer. Never opens a registry."""
    data = validate_isf(read_json(path))
    profile = os.environ.get("USERPROFILE")
    if not profile:
        raise ValueError("Windows writer profile required")
    return [
        dict(
            kind="verification_results",
            id="arx5-" + data["report_fingerprint"][:24] + "-" + r["provider_id"],
            status="DETECTED" if r["presence"] == "PRESENT" else "UNKNOWN",
            method="Read ARX provider observation",
            result=r["presence"] + " / " + r["execution_health"],
            version="arx-isf/1",
            profile=profile,
            evidence=[str(Path(path).resolve())],
            data={
                "observation": r,
                "context_id": data["context_id"],
                "report_fingerprint": data["report_fingerprint"],
            },
        )
        for r in data["records"]
    ]


def write_new(path, content, binary=False):
    with Path(path).open(
        "xb" if binary else "x",
        **({} if binary else {"encoding": "utf-8", "newline": ""}),
    ) as dest:
        dest.write(content)


def export(path, report, public_safe=False):
    data = public(report) if public_safe else validate(report)
    fmt = Path(path).suffix.lower()

    def clean(value):
        from arx.core.evidence import SENSITIVE

        if isinstance(value, dict):
            return {
                k: "<redacted>" if SENSITIVE.search(k) else clean(v)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            if re.search(
                r"(?i)(?:-----BEGIN [^-]*PRIVATE KEY-----|\bBearer\s+\S+|\b(?:token|password|api[_-]?key)\s*[:=]\s*\S+|(?:https?|postgres(?:ql)?|mysql)://[^\s/]+:[^\s/]+@|\bsk-(?:proj-)?[A-Za-z0-9_-]{16,})",
                value,
            ):
                return "<redacted>"
        return value

    data = clean(data)
    raw = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if fmt == ".json":
        return write_new(path, raw + "\n")
    if fmt == ".html":
        table = "".join(
            "<tr>"
            + "".join(
                "<td>" + html.escape(str(v or "—")) + "</td>"
                for v in (
                    i,
                    r["presence"],
                    r["execution_health"],
                    r["verification"],
                    r["version"],
                )
            )
            + "</tr>"
            for i, r in sorted(data["providers"].items())
        )
        return write_new(
            path,
            "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>ARX engineering report</title><style>body{font:16px system-ui;color:#172b2d;margin:3vw auto;width:92%}h1{color:#095e62}"
            "table{border-collapse:collapse;width:100%}td,th{text-align:left;border-bottom:1px solid #ccd8d4;padding:.6em}pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer;padding:1em 0}</style>"
            "<h1>Engineering observation</h1><p>ARX "
            + html.escape(data["scanner"]["version"])
            + " · "
            + html.escape(str(data["generated_at"]))
            + "</p>"
            "<table><thead><tr><th>Provider<th>Presence<th>Execution<th>Verification<th>Version</tr></thead><tbody>"
            + table
            + "</tbody></table><details><summary>Full evidence</summary><pre>"
            + html.escape(raw)
            + "</pre></details></html>",
        )
    if fmt == ".md":
        return write_new(
            path,
            "# ARX engineering observation\n\n"
            + "\n".join("    " + s for s in raw.splitlines())
            + "\n",
        )
    rows = [
        [i, *[r[k] for k in STATES], r["version"] or ""]
        for i, r in sorted(data["providers"].items())
    ]
    header = ["provider", *STATES, "version"]
    if fmt == ".csv":
        out = io.StringIO()
        csv.writer(out).writerows([header, *rows])
        return write_new(path, out.getvalue())
    if fmt == ".xlsx":
        try:
            from openpyxl import Workbook
        except ImportError as ex:
            raise ValueError(
                "XLSX export requires the optional openpyxl package"
            ) from ex
        book = Workbook()
        sheet = book.active
        sheet.title = "Providers"
        for row in [header, *rows]:
            sheet.append(row)
        out = io.BytesIO()
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter

        for cell in sheet[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="095E62")
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for col in range(1, len(header) + 1):
            sheet.column_dimensions[get_column_letter(col)].width = 24
        book.save(out)
        return write_new(path, out.getvalue(), True)
    if fmt == ".pdf":
        try:
            from reportlab.pdfgen.canvas import Canvas
        except ImportError as ex:
            raise ValueError(
                "PDF export requires the optional reportlab package"
            ) from ex
        out = io.BytesIO()
        canvas = Canvas(out)
        canvas.setTitle("ARX engineering provider inventory")

        def page():
            canvas.setFillColorRGB(0.04, 0.31, 0.32)
            canvas.setFont("Helvetica-Bold", 20)
            canvas.drawString(40, 794, "Engineering provider inventory")
            canvas.setFont("Helvetica", 10)
            canvas.drawString(
                40,
                773,
                "ARX "
                + data["scanner"]["version"]
                + "   |   "
                + str(data["generated_at"]),
            )
            canvas.setFont("Helvetica-Bold", 9)
            for x, label in zip(
                (40, 150, 293, 410),
                ("Provider", "Presence", "Execution", "Verification"),
            ):
                canvas.drawString(x, 746, label)
            canvas.line(40, 739, 550, 739)
            canvas.setFillColorRGB(0.1, 0.14, 0.15)
            canvas.setFont("Helvetica", 9)
            return 720

        y = page()
        for row in rows:
            if y < 50:
                canvas.showPage()
                y = page()
            for x, value in zip((40, 150, 293, 410), (row[0], row[1], row[3], row[5])):
                canvas.drawString(x, y, value)
            y -= 16
        canvas.save()
        return write_new(path, out.getvalue(), True)
    raise ValueError("Supported exports: JSON, HTML, Markdown, CSV, PDF and XLSX")
