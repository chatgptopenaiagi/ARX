"""Assemble ARX evidence using the existing GPU, resource and project rule engines."""

import os
import platform
import shutil
import time
from pathlib import Path

from arx import __version__
from arx.core.models import ToolRecord, Evidence, EvidenceKind, serialize, utc_now
from arx.machine.gpu_compute import analyze_resources, detect_gpu_compute
from arx.machine.windows import PROBES
from .catalog import ADVICE, CREATIVE, GROUPS
from .files import path_kind, fingerprint, local, observation_counts, children
from .projects import evaluate, inspect, preflight
from .providers import context, inventory, version_probe

SCHEMA = "5.0"
SECTIONS = (
    "machine process_context providers capabilities python_environments native_toolchains gpu_compute "
    "android databases creative_tools resources project compatibility contradictions production_preflight "
    "historical_comparison recommendations evidence limitations"
).split()


def hardware(quick):
    import json
    from arx.machine.gpu_compute import _run

    data = {}
    system = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32"
    ps = system / "WindowsPowerShell/v1.0/powershell.exe"
    if os.name == "nt" and ps.is_file():
        script = (
            "$WarningPreference='SilentlyContinue';$m=Get-CimInstance Win32_OperatingSystem;"
            "$r=@{memory=@{total_bytes=[long]$m.TotalVisibleMemorySize*1024;available_bytes=[long]$m.FreePhysicalMemory*1024};"
            "cpu=Get-CimInstance Win32_Processor|Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors;"
            "storage=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3'|Select-Object @{n='DriveLetter';e={$_.DeviceID.TrimEnd(':')}},@{n='SizeRemaining';e={$_.FreeSpace}},Size)};"
        )
        if not quick:
            script += (
                "$r.gpu=@(Get-CimInstance Win32_VideoController|Select-Object Name,AdapterRAM,DriverVersion,VideoProcessor);"
                "$r.services=@(Get-Service -Name 'postgresql*','MSSQL*','MySQL*','MariaDB*' -ErrorAction SilentlyContinue|Select-Object Name,@{n='status';e={$_.Status.ToString()}});"
            )
        result = _run(
            [
                str(ps),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script + "$r|ConvertTo-Json -Compress -Depth 4",
            ],
            15,
        )
        if result["ok"]:
            try:
                data = json.loads(result["stdout"])
            except ValueError:
                pass
    data["os"] = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "architecture": platform.machine(),
    }
    data.setdefault("cpu", {"NumberOfLogicalProcessors": os.cpu_count()})
    return data


def observe(*args, **kwargs):
    counts = dict(
        directories_examined=0,
        directory_entries_examined=0,
        truncated_directories=0,
        access_denied_locations=0,
    )
    token = observation_counts.set(counts)
    try:
        report = _observe(*args, **kwargs)
        report["observation"]["metrics"].update(counts)
        if counts["truncated_directories"] or counts["access_denied_locations"]:
            report["limitations"].append(
                "Some directories were inaccessible or exceeded the entry budget."
            )
        return report
    finally:
        observation_counts.reset(token)


def _observe(
    scope="standard",
    project_path=None,
    roots=(),
    creative_manifest=None,
    verify=None,
    target=None,
    budget=None,
):
    if (
        scope not in ("quick", "standard", "deep", "project")
        or scope == "project"
        and not project_path
    ):
        raise ValueError("Invalid scope or missing project directory")
    if len(roots) > 12 or roots and scope not in ("deep", "project"):
        raise ValueError(
            "Up to 12 explicit roots are supported in deep or project scope"
        )
    if budget is not None and (type(budget) != int or budget < 0):
        raise ValueError("Expected a nonnegative byte count")
    roots = tuple(Path(p).absolute() for p in roots)
    if any(not local(p) or not p.is_dir() for p in roots):
        raise ValueError("Invalid provider root")
    start = time.perf_counter()
    when = utc_now()
    ctx = context()
    proj = inspect(project_path) if project_path else None
    packages = (
        {r["package"] for r in proj["requirements"] if r["package"]} if proj else set()
    )
    rows, runtimes, msvc, android, historical, metrics = inventory(
        ctx,
        Path(proj["root"]) if proj else None,
        roots,
        creative_manifest,
        scope,
        packages,
    )
    if verify:
        version_probe(rows[verify])
        metrics["provider_probes"] += 1
        metrics["probe_timeouts"] += int(rows[verify]["execution_health"] == "TIMEOUT")
    machine = hardware(scope == "quick")
    gpu = {}
    if scope != "quick":
        system = (
            Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/nvidia-smi.exe"
        )
        gpu = serialize(
            detect_gpu_compute(
                machine.get("gpu"),
                msvc=msvc,
                passive=True,
                smi_path=str(system) if system.is_file() else None,
            )
        )
        from arx.machine.gpu_compute import _libraries

        for runtime in runtimes:
            site = Path(runtime["metadata_scope"])
            for rel, destination, prefixes in (
                ("torch", "cudnn", ("cudnn",)),
                ("nvidia/cudnn", "cudnn", ("cudnn",)),
                ("tensorrt_libs", "tensorrt", ("nvinfer", "nvonnxparser")),
            ):
                base = site / rel
                libraries = _libraries(base, prefixes)
                if rel == "tensorrt_libs":
                    libraries.extend(
                        {
                            "component": "nvinfer",
                            "path": str(p),
                            "artifact_kind": "runtime_library",
                            "runtime_loadable": True,
                            "development_link_role": False,
                            "load_verification": "NOT_TESTED",
                        }
                        for p in children(base)
                        if p.name.lower().startswith("nvinfer")
                        and p.suffix.lower() == ".dll"
                    )
                for lib in libraries:
                    lib.update(scope="interpreter", interpreter=runtime["path"])
                    key = (
                        (
                            "runtime_providers"
                            if destination == "cudnn"
                            else "runtime_libraries"
                        )
                        if lib["runtime_loadable"]
                        else "import_libraries"
                    )
                    gpu[destination][key].append(lib)
                    gpu[destination]["status"] = "present"
        loaders = {}
        for api, file in (
            ("nvml", "nvml.dll"),
            ("vulkan", "vulkan-1.dll"),
            ("opencl", "OpenCL.dll"),
            ("directml", "DirectML.dll"),
        ):
            path = system.parent / file
            loaders[api] = {
                "presence": "PRESENT" if path.is_file() else "NOT_FOUND_IN_SCOPE",
                "path": str(path) if path.is_file() else None,
                "scope": "system directory",
                "load_verification": "NOT_TESTED",
                "device_execution": "NOT_TESTED",
            }
        gpu["loaders"] = loaders
        gpu["shared_memory_bytes"] = None
        metrics["provider_probes"] += 2 if system.is_file() else 0
    res = analyze_resources(machine.get("memory"), machine.get("storage"))
    workspace = Path(proj["root"]) if proj else Path.cwd()
    res.update(
        workspace=str(workspace),
        workspace_free_bytes=shutil.disk_usage(workspace).free,
        estimates={
            k: None
            for k in (
                "download",
                "extracted",
                "installation",
                "intermediates",
                "packaging",
                "temporary",
                "peak",
            )
        },
    )
    res["build_locations"] = [
        {"drive": v["drive"], "free_bytes": v["free_bytes"]}
        for v in sorted(
            res["volumes"], key=lambda v: v.get("free_bytes") or 0, reverse=True
        )
    ]
    res["cache_locations"] = [
        str(p)
        for p in (
            Path.home() / ".cargo/registry",
            Path.home() / ".gradle/caches",
            Path(os.environ.get("LOCALAPPDATA", Path.home())) / "pip/Cache",
        )
        if p.is_dir()
    ]
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class MemoryCounters(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("faults", wintypes.DWORD),
                ("peak", ctypes.c_size_t),
                ("remaining", ctypes.c_size_t * 7),
            ]

        counters = MemoryCounters()
        counters.size = ctypes.sizeof(counters)
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1),
            ctypes.byref(counters),
            counters.size,
        ):
            metrics["process_peak_working_set_bytes"] = counters.peak
    rules = (
        [
            evaluate(req, rows, runtimes, when, platform.system(), android)
            for req in proj["requirements"]
        ]
        if proj
        else []
    )
    if proj:
        for row in rows.values():
            row["project_relevance"] = "NOT_REQUIRED"
        for rule in sorted(rules, key=lambda r: r["project_relevance"], reverse=False):
            for i in rule["providers"]:
                relevance = (
                    "ALTERNATIVE"
                    if len(rule["providers"]) > 1
                    else rule["project_relevance"]
                )
                if rows[i]["project_relevance"] != "REQUIRED":
                    rows[i]["project_relevance"] = relevance
    caps = {}
    for name, ids in GROUPS.items():
        members = ids.split()
        found = [i for i in members if rows[i]["presence"] == "PRESENT"]
        caps[name] = {
            "providers": members,
            "observed_providers": found,
            "presence": "PRESENT"
            if found
            else "UNKNOWN"
            if any(rows[i]["presence"] == "UNKNOWN" for i in members)
            else "NOT_FOUND_IN_SCOPE",
            "verification": "OBSERVED" if found else "NOT_TESTED",
            "workload_verification": "NOT_TESTED",
        }
    for name, cap in caps.items():
        found = [rows[i] for i in cap["observed_providers"]]
        cap.update(
            resolution="MULTIPLE_PROVIDERS"
            if len(found) > 1
            else found[0]["resolution"]
            if found
            else "UNKNOWN",
            execution_health=found[0]["execution_health"]
            if len(found) == 1
            else "NOT_TESTED",
            compatibility="UNKNOWN",
            resource_feasibility="UNKNOWN",
            project_relevance="UNKNOWN",
        )
        if proj:
            relevant = [rows[i]["project_relevance"] for i in cap["providers"]]
            cap["project_relevance"] = next(
                (s for s in ("REQUIRED", "ALTERNATIVE", "OPTIONAL") if s in relevant),
                "NOT_REQUIRED",
            )
    contradictions = []

    def issue(code, observations, reason, uncertainty, next_test):
        contradictions.append(
            dict(
                id=code,
                observations=serialize(observations),
                context_id=ctx["id"],
                observed_at=when,
                interpretation=reason,
                uncertainty=uncertainty,
                next_test=next_test,
            )
        )

    for ident, row in rows.items():
        if row["execution_health"] in ("PROBE_FAILED", "ACCESS_DENIED", "TIMEOUT"):
            issue(
                ident + ".execution",
                [row["locations"], row["evidence"]],
                "Executable presence survives a failed invocation.",
                "Workload health in another context is unknown.",
                ADVICE.get(ident, "Verify in the selected process context."),
            )
    if (
        ctx["rustup_home_access"] == "ACCESS_DENIED"
        and rows["rustc"]["presence"] == "PRESENT"
    ):
        issue(
            "rustup.home_access",
            [
                {
                    "source": "current process directory enumeration",
                    "access": "ACCESS_DENIED",
                },
                {"source": "file observation", "path": rows["rustc"]["path"]},
            ],
            "The current process can resolve the Rust proxy but cannot enumerate its selected Rustup home.",
            "Compilation and the active toolchain remain unverified in this context.",
            "Compare the caller's effective administrator status and Rustup home with the known working shell.",
        )
    if msvc["provider_installed"] and not msvc["current_resolution"]["resolved"]:
        issue(
            "cl.context",
            [msvc["providers"], msvc["current_resolution"]],
            "Installed compiler is outside the current PATH.",
            "Compilation requires separate verification.",
            ADVICE["cl"],
        )
    for item in gpu.get("contradictions", []):
        issue(
            item["code"],
            [item, gpu["gpus"], gpu["nvidia_tooling_gpus"]],
            item.get("reason") or item.get("interpretation"),
            "Device correlation from a single matching vendor is inferred.",
            "Compare device identifiers in the two sources.",
        )
    readiness = (
        [
            preflight(t, proj, rows, rules, res, budget)
            for t in ([target] if target else proj["targets"])
        ]
        if proj
        else []
    )
    selected_python = next(
        (r for r in runtimes if r["path"] == rows["python"]["path"]), None
    )
    if selected_python and len(runtimes) > 1:
        selected_names = {p["name"] for p in selected_python["packages"]}
        for runtime in runtimes:
            extra = {p["name"] for p in runtime["packages"]} - selected_names
            if extra:
                issue(
                    "python.environment_packages",
                    [
                        {
                            "interpreter": runtime["path"],
                            "metadata_observed": sorted(extra),
                        },
                        {
                            "interpreter": selected_python["path"],
                            "not_observed_in_prefix": sorted(extra),
                        },
                    ],
                    "Package metadata differs between interpreter prefixes.",
                    "Import and workload behavior are untested.",
                    "Select the project interpreter and verify the required import there.",
                )
    evidence = [
        {
            "source": "bounded local provider and metadata observation",
            "observed_at": when,
        },
        *historical,
    ]
    mode = dict(
        scope=scope,
        detector_version=__version__,
        coverage_id=fingerprint(
            [
                scope,
                ctx["path"],
                list(map(str, roots)),
                str(creative_manifest),
                str(project_path),
            ]
        ),
        roots=list(map(str, roots)),
        runtime_probe=verify,
    )
    metrics["duration_seconds"] = round(time.perf_counter() - start, 5)
    limitations = [
        "Directory samples and known paths are bounded. Omission does not establish uninstallation.",
        "Provider versions and package metadata do not establish workload health.",
    ]
    if not machine.get("memory"):
        limitations.append("Windows CIM memory inventory was unavailable.")
    return dict(
        schema_version=SCHEMA,
        scanner=dict(name="ARX", version=__version__),
        observation={**mode, "metrics": metrics},
        generated_at=when,
        machine=machine,
        process_context=ctx,
        providers=rows,
        capabilities=caps,
        python_environments=runtimes,
        native_toolchains=serialize(msvc),
        gpu_compute=gpu,
        android=android,
        databases={
            "clients": [
                i
                for i in "sqlite3 psql sqlcmd sqllocaldb mysql mariadb duckdb".split()
                if rows[i]["presence"] == "PRESENT"
            ],
            "services": machine.get("services", []),
            "endpoints": "NOT_TESTED",
            "authorized_connection": "NOT_TESTED",
            "fts5": "NOT_TESTED",
        },
        creative_tools={
            "supported": CREATIVE,
            "present": [i for i in CREATIVE if rows[i]["presence"] == "PRESENT"],
            "historical": historical,
        },
        resources=res,
        project=proj,
        compatibility=rules,
        contradictions=contradictions,
        production_preflight=readiness,
        historical_comparison=None,
        recommendations=[c["next_test"] for c in contradictions],
        evidence=evidence,
        limitations=limitations,
    )


def legacy_machine(report):
    """Project passive observations into the original Machine DNA API."""
    tools = {}
    for name, spec in PROBES.items():
        ident = {
            "powershell": "pwsh",
            "maven": "mvn",
            "github_cli": "gh",
            "cuda": "nvcc",
            "rust": "rustc",
            "nvidia_smi": "nvidia-smi",
        }.get(name, name)
        row = report["providers"].get(ident, {})
        found = row.get("presence") == "PRESENT"
        tools[name] = ToolRecord(
            name,
            found,
            row.get("version"),
            row.get("path"),
            [
                Evidence(
                    EvidenceKind.OBSERVED,
                    "bounded lookup",
                    row.get("presence", "UNKNOWN"),
                    "metadata",
                )
            ],
            probe_method="metadata",
            execution_health=row.get("execution_health", "NOT_TESTED"),
        )
    runtimes = [
        {
            **r,
            "healthy": None,
            "health_status": "unknown",
            "health_reason": "Metadata only",
            "architecture_bits": {"x64": "64-bit", "x86": "32-bit"}.get(
                r["architecture"]
            ),
            "exists": True,
            "detection_status": r["kind"],
            "evidence": [],
        }
        for r in report["python_environments"]
    ]
    dotnet = []
    prefix = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "dotnet/shared"

    for framework in children(prefix):
        dotnet.extend(
            dict(name=framework.name, version=p.name, path=str(p), evidence=[])
            for p in children(framework)
            if p.is_dir()
        )
    return {
        **report["machine"],
        "generated_at": report["generated_at"],
        "gpu_compute": report["gpu_compute"],
        "resource_pressure": report["resources"],
        "msvc": report["native_toolchains"],
        "tools": tools,
        "python_installations": runtimes,
        "dotnet_runtimes": dotnet,
        "sdk_hints": {
            k.lower(): {"detected": path_kind(Path(v)) == "directory", "path": v}
            for k, v in report["process_context"]["environment"].items()
            if k in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME", "CUDA_PATH")
        },
        "environment": {},
        "evidence": [],
    }
