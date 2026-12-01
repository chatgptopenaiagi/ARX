"""ARX engineering subcommands. Report queries and comparison are offline."""

import json
import re
from pathlib import Path
from .catalog import ADVICE, GROUPS
from .engine import observe
from .projects import inspect
from .providers import VERSION
from .reports import (
    compare,
    export,
    isf_export,
    load,
    validate_isf,
    write_new,
    writer_batch,
)

NAMES = {
    "schema",
    "verify-sqlite",
    "verify-rust-workload",
    "scan",
    "providers",
    "capabilities",
    "explain",
    "compatibility",
    "contradictions",
    "export",
    "verify-report",
    "isf-export",
    "isf-dry-run",
    "verify-provider",
    "anticipate",
    "wheel-check",
}


def configure(sub):
    for name in sorted(NAMES):
        p = sub.add_parser(
            name,
            help={
                "scan": "observe machine and provider metadata",
                "verify-provider": "execute a selected Rust version probe",
                "compare": "compare existing observations",
                "isf-dry-run": "validate an exchange file and prepare writer records",
                "anticipate": "assess a proposed version against project rules",
                "wheel-check": "compare wheel tags with an interpreter",
            }.get(name, name.replace("-", " ") + " engineering evidence"),
        )
        if name in (
            "scan",
            "capabilities",
            "providers",
            "explain",
            "compatibility",
            "contradictions",
            "verify-provider",
            "anticipate",
            "wheel-check",
        ):
            p.add_argument(
                "--scope",
                choices=["quick", "standard", "deep", "project"],
                default="standard",
            )
            p.add_argument("--path", dest="project_dir", type=Path)
            p.add_argument("--root", action="append", default=[], type=Path)
            p.add_argument("--creative-manifest", type=Path)
        if name in (
            "providers",
            "capabilities",
            "explain",
            "contradictions",
            "anticipate",
            "wheel-check",
        ):
            p.add_argument(
                "--report", type=Path, help="read an existing report without rescanning"
            )
        if name == "explain":
            p.add_argument("subject")
        if name == "verify-provider":
            p.add_argument("provider", choices=["rustc", "cargo", "rustup"])
        if name == "anticipate":
            p.add_argument("provider")
            p.add_argument("proposed_version")
            p.add_argument(
                "--architecture",
                choices=["x86", "x64", "arm64", "arm64-v8a", "armeabi-v7a", "x86_64"],
            )
            p.add_argument("--workspace-bytes", type=int)

        if name == "wheel-check":
            p.add_argument("wheel")
            p.add_argument("--interpreter", required=True)
        if name in ("export", "verify-report", "isf-export", "isf-dry-run"):
            p.add_argument("input", type=Path)
        if name == "export":
            p.add_argument("--public", action="store_true")
        p.add_argument(
            "-o", "--output", type=Path, default=__import__("argparse").SUPPRESS
        )
        p.add_argument(
            "--json", action="store_true", help="emit structured JSON (default)"
        )


def wheel_check(filename, runtime):
    from packaging.utils import parse_wheel_filename
    from packaging.tags import compatible_tags, cpython_tags

    _, _, _, tags = parse_wheel_filename(Path(filename).name)
    abi = runtime.get("abi")
    plat = {"x64": "win_amd64", "x86": "win32", "arm64": "win_arm64"}.get(
        runtime.get("architecture")
    )
    if not abi or not plat or not re.fullmatch(r"3[0-9]{1,2}t?", abi):
        return {
            "compatibility": "UNKNOWN",
            "reason": "Interpreter ABI or platform unobserved",
        }
    version = (3, int(abi[1:].rstrip("t")))
    interp = "cp" + abi.rstrip("t")
    supported = set(cpython_tags(version, ["cp" + abi], [plat])) | set(
        compatible_tags(version, interp, [plat])
    )
    matched = sorted(str(t) for t in tags & supported)
    return dict(
        compatibility="COMPATIBLE" if matched else "INCOMPATIBLE",
        matched_tags=matched,
        platform=plat,
        abi=abi,
        verification_scope="wheel filename tags and observed CPython DLL ABI; imports not tested",
    )


def run(args):
    name = args.command
    dest = getattr(args, "output", None)
    if name == "schema":
        from .schema import contract

        data = contract()
    elif name == "compare":
        data = compare(load(args.target), load(args.new_report))
    elif name == "isf-dry-run":
        data = writer_batch(args.input)
    elif name in ("export", "verify-report", "isf-export"):
        report = load(args.input)
        if name == "export":
            if not dest:
                raise ValueError(
                    "Select an output filename including the format extension"
                )
            export(dest, report, args.public)
            return 0
        data = (
            {"valid": True, "schema_version": report["schema_version"]}
            if name == "verify-report"
            else validate_isf(isf_export(report))
        )
    elif name == "project":
        data = inspect(args.project_dir)
    else:
        project = getattr(args, "project_dir", None) or getattr(args, "path", None)
        if name in ("compatibility", "preflight") and not project:
            raise ValueError("Select a project with --path")
        source = getattr(args, "report", None)
        report = (
            load(source)
            if source
            else observe(
                "project" if project else getattr(args, "scope", "standard"),
                project,
                getattr(args, "root", ()),
                getattr(args, "creative_manifest", None),
                getattr(args, "provider", None) if name == "verify-provider" else None,
                getattr(args, "target", None),
                getattr(args, "workspace_bytes", None),
            )
        )
        if name == "explain":
            key = args.subject.lower()
            ids = (
                GROUPS[key].split()
                if key in GROUPS
                else [key]
                if key in report["providers"]
                else []
            )
            if not ids:
                raise ValueError("Unknown provider or capability")
            data = [
                {**report["providers"][i], "advisory": ADVICE.get(i)}
                for i in ids
                if i in report["providers"]
            ]
        elif name == "anticipate":
            if not VERSION.fullmatch(args.proposed_version):
                raise ValueError("Expected a numeric proposed version")
            from .forecast import forecast

            data = forecast(
                report,
                args.provider,
                args.proposed_version,
                args.architecture,
                args.workspace_bytes,
            )
        elif name == "wheel-check":
            runtime = next(
                (
                    r
                    for r in report["python_environments"]
                    if Path(r["path"]) == Path(args.interpreter)
                ),
                None,
            )
            if runtime is None:
                raise ValueError("Interpreter is outside this observation")
            data = wheel_check(args.wheel, runtime)
        elif name == "verify-sqlite":
            from .workload import verify_sqlite

            verify_sqlite(report)
            data = report
        elif name == "verify-rust-workload":
            from .workload import verify_rust

            verify_rust(report)
            data = report
        elif name == "verify-provider":
            data = report
        elif name == "preflight":
            data = report["production_preflight"]
        elif name == "scan":
            data = report
        else:
            data = report[name]
    if name in ("scan", "verify-provider", "verify-rust-workload", "verify-sqlite"):
        from .reports import validate

        validate(data)
    if dest:
        write_new(dest, json.dumps(data, indent=2, ensure_ascii=True) + "\n")
    else:
        print(json.dumps(data, indent=2, ensure_ascii=True))
    if (
        name == "verify-rust-workload"
        and data["providers"]["rustc"]["verification"] != "FUNCTIONALLY_VERIFIED"
    ):
        return 3
    if (
        name == "verify-provider"
        and data["providers"][args.provider]["execution_health"] != "HEALTHY"
    ):
        return 3
    if name == "verify-sqlite" and data["databases"]["fts5"] != "FUNCTIONALLY_VERIFIED":
        return 3
    if name == "preflight" and any(r["status"] == "BLOCKED" for r in data):
        return 3
    return 0
