"""Static manifest facts and target-specific rules. No build scripts are evaluated."""

import json
import re
from pathlib import Path
from xml.etree import ElementTree

try:
    import tomllib
except ImportError:
    import tomli as tomllib

from arx.project.versions import python_version_satisfies
from .catalog import TARGETS
from .files import children, local, read_bytes, reparse, unique

FORMATS = {
    "index.html": ("HTML", "web"),
    "pyproject.toml": ("Python", "whl"),
    "requirements.txt": ("Python", None),
    "cargo.toml": ("Rust", "rust-native"),
    "cargo.lock": ("Rust", None),
    "package.json": ("JavaScript", "web"),
    "package-lock.json": ("JavaScript", None),
    "pubspec.yaml": ("Dart", "flutter"),
    "cmakelists.txt": ("C/C++", "native-library"),
    "pom.xml": ("Java", None),
    "build.gradle": ("Gradle", None),
    "build.gradle.kts": ("Gradle", None),
    "settings.gradle": ("Gradle", None),
    "settings.gradle.kts": ("Gradle", None),
    "androidmanifest.xml": ("Android", "apk"),
    "global.json": (".NET", None),
    "dockerfile": ("Docker", None),
    "compose.yaml": ("Docker", None),
    "compose.yml": ("Docker", None),
    ".csproj": (".NET", None),
    ".sln": (".NET", None),
}
SKIP = {
    ".git",
    "build",
    "dist",
    "node_modules",
    "target",
    "release",
    "vendor",
    "bin",
    "obj",
    ".venv",
    "venv",
    "artifacts",
    "wheelhouse",
    "backups",
    "evidence",
    ".gradle",
    "site-packages",
}
PACKAGE_CAP = {
    "torch": "python",
    "numpy": "python",
    "scipy": "python",
    "opencv-python": "python",
    "pillow": "python",
    "psycopg": "python",
    "psycopg2": "python",
    "duckdb": "python",
    "onnxruntime-gpu": "python",
}
SAFE_SPEC = re.compile(r"[0-9a-zA-Z.<>=^~,!*+ |_-]{1,80}")


def inspect(root):
    root = Path(root).absolute()
    if not local(root) or not root.is_dir() or reparse(root):
        raise ValueError("Select a local project directory")
    manifests, requirements, languages, targets, limitations = [], [], set(), set(), []
    facts = {
        "database_dependencies": [],
        "gpu_dependencies": [],
        "target_architectures": [],
        "android_sdk_levels": [],
        "signing": [],
        "test_frameworks": [],
        "creative_dependencies": [],
        "gradle_wrapper_versions": [],
        "java_targets": [],
    }
    dirs = [(root, 0)]
    visited = 0

    def need(source, choices, spec=None, relevance="REQUIRED", package=None):
        value = spec if isinstance(spec, str) and SAFE_SPEC.fullmatch(spec) else None
        row = dict(
            source=source,
            providers=choices,
            version_range=value,
            project_relevance=relevance,
            package=package,
        )
        if row not in requirements:
            requirements.append(row)

    def dependency(source, value, relevance):
        if not isinstance(value, str):
            return
        m = re.fullmatch(
            r"([A-Za-z0-9][A-Za-z0-9_.-]{0,80})(?:\[[^\]]{0,80}\])?\s*([<>=!~0-9a-zA-Z.,*+ -]{0,80})",
            value.strip(),
        )
        if m:
            dep = m[1].lower().replace("_", "-")
            if dep in (
                "psycopg",
                "psycopg2",
                "psycopg2-binary",
                "sqlalchemy",
                "duckdb",
                "pymysql",
                "pyodbc",
            ):
                facts["database_dependencies"].append(dep)
            if dep in ("onnxruntime-gpu", "tensorrt", "cupy", "pycuda"):
                facts["gpu_dependencies"].append(dep)
            if dep in ("pytest", "hypothesis", "nose"):
                facts["test_frameworks"].append(dep)
            need(
                source,
                ["python"],
                m[2].strip() or None,
                relevance,
                m[1].lower().replace("_", "-"),
            )

    while dirs and visited < 80 and len(manifests) < 120:
        directory, depth = dirs.pop(0)
        visited += 1
        for p in children(directory, 256):
            if reparse(p) or p.name.startswith(".") or p.name.lower() in SKIP:
                continue
            if p.is_dir():
                if depth < 3:
                    dirs.append((p, depth + 1))
                continue
            name = p.name.lower()
            if name == "gradle-wrapper.properties":
                try:
                    wrapper = read_bytes(p, 16384).decode("utf-8-sig")
                    match = re.search(
                        r"(?m)^distributionUrl=.*?/gradle-([\d.]+)-(?:bin|all)\.zip\s*$",
                        wrapper,
                    )
                    if match:
                        facts["gradle_wrapper_versions"].append(match[1])
                except (ValueError, OSError):
                    pass
            fmt = (
                name
                if name in FORMATS
                else "requirements.txt"
                if re.fullmatch(r"requirements[.-][\w.-]{1,60}\.txt", name)
                else p.suffix.lower()
            )
            if fmt not in FORMATS:
                continue
            source = p.relative_to(root).as_posix()
            try:
                raw = read_bytes(p).decode("utf-8-sig")
                lang, target = FORMATS[fmt]
                langs = {lang}
                if fmt in ("package.json", "package-lock.json", "global.json"):
                    obj = json.loads(raw, object_pairs_hook=unique)
                    if not isinstance(obj, dict):
                        raise ValueError("Expected object")
                if fmt in ("pyproject.toml", "cargo.toml", "cargo.lock"):
                    obj = tomllib.loads(raw)
                if fmt in ("androidmanifest.xml", "pom.xml", ".csproj"):
                    if "<!DOCTYPE" in raw.upper():
                        raise ValueError("Unsupported XML declaration")
                    ElementTree.fromstring(raw)
                if fmt == "pyproject.toml":
                    project = obj.get("project", {})
                    if not project and "build-system" not in obj:
                        target = None
                    need(source, ["python"], project.get("requires-python"))
                    for dep in project.get("dependencies", [])[:200]:
                        dependency(source, dep, "REQUIRED")
                    for deps in project.get("optional-dependencies", {}).values():
                        for dep in deps[:100]:
                            dependency(source, dep, "OPTIONAL")
                elif fmt == "requirements.txt":
                    for line in raw.splitlines()[:256]:
                        dependency(source, line.split("#", 1)[0].strip(), "REQUIRED")
                    need(source, ["python"])
                elif fmt == "cargo.toml":
                    if "lib" in obj or (p.parent / "src/lib.rs").is_file():
                        target = "native-library"
                    v = obj.get("package", {}).get("rust-version")
                    need(source, ["rustc"], ">=" + v if isinstance(v, str) else None)
                    need(source, ["cargo"])
                    deps = obj.get("dependencies", {})
                    for db in (
                        "postgres",
                        "tokio-postgres",
                        "rusqlite",
                        "duckdb",
                        "mysql",
                    ):
                        if db in deps:
                            facts["database_dependencies"].append(db)
                    for gpu in ("cudarc", "cust", "ash", "vulkano"):
                        if gpu in deps:
                            facts["gpu_dependencies"].append(gpu)
                elif fmt == "package.json":
                    need(source, ["node"], obj.get("engines", {}).get("node"))
                    deps = {
                        **obj.get("dependencies", {}),
                        **obj.get("devDependencies", {}),
                    }
                    scripts = obj.get("scripts", {})
                    web_deps = {
                        "vite",
                        "next",
                        "react",
                        "vue",
                        "@angular/core",
                        "svelte",
                        "webpack",
                        "express",
                        "astro",
                    }
                    if (
                        not web_deps.intersection(deps)
                        and not (p.parent / "index.html").is_file()
                        and not any(
                            isinstance(command, str)
                            and re.search(
                                r"\b(vite|webpack|next|astro|react-scripts)\b", command
                            )
                            for command in scripts.values()
                        )
                    ):
                        target = None
                    for key in ("axe-core", "@mermaid-js/mermaid-cli", "playwright"):
                        if key in deps:
                            facts["creative_dependencies"].append(key)
                    for key in ("jest", "vitest", "@playwright/test", "mocha"):
                        if key in deps:
                            facts["test_frameworks"].append(key)
                    manager = str(obj.get("packageManager", "")).split("@")[0]
                    need(
                        source,
                        [manager]
                        if manager in ("pnpm", "npm", "yarn")
                        else ["npm", "pnpm", "yarn"],
                    )
                elif fmt == "pubspec.yaml":
                    need(source, ["dart"])
                    if re.search(r"(?m)^\s+sdk:\s*flutter\s*$", raw):
                        need(source, ["flutter"])
                    else:
                        target = None
                elif fmt == "cmakelists.txt":
                    cmake_text = re.sub(r"(?m)#[^\n]*", "", raw)
                    minimum = re.search(
                        r"cmake_minimum_required\s*\(\s*VERSION\s+(\d+(?:\.\d+){1,2})",
                        cmake_text,
                        re.I,
                    )
                    need(source, ["cmake"], ">=" + minimum[1] if minimum else None)
                    cuda = re.search(
                        r"find_package\s*\(\s*CUDAToolkit(?:\s+(\d+(?:\.\d+){0,2}))?([^)]*)\)",
                        cmake_text,
                        re.I,
                    )
                    if cuda:
                        need(
                            source,
                            ["nvcc"],
                            ">=" + cuda[1] if cuda[1] else None,
                            "REQUIRED" if "REQUIRED" in cuda[2].upper() else "OPTIONAL",
                        )
                    need(source, ["cl", "clang", "gcc"])
                elif fmt == "pom.xml":
                    need(source, ["mvn"])
                    need(source, ["javac"])
                elif lang == "Gradle":
                    need(source, ["gradlew", "gradle"])
                    raw = re.sub(r"/\*.*?\*/|//[^\n]*", "", raw, flags=re.S)
                    for field, value in re.findall(
                        r"\b(compileSdk(?:Version)?|targetSdk(?:Version)?|minSdk(?:Version)?)\s*=?\s*(\d{1,3})\b",
                        raw,
                    ):
                        facts["android_sdk_levels"].append(field + "=" + value)
                        if field.startswith("compileSdk"):
                            need(source, ["android-sdk"], "==" + value)
                    for ver in re.findall(r"JavaVersion\.VERSION_(\d+)", raw):
                        facts["java_targets"].append(ver)
                        need(source, ["javac"], ">=" + ver)
                    if re.search(
                        r"signingConfig\s*(?:=|\s)\s*signingConfigs\.debug", raw
                    ):
                        facts["signing"].append("debug signing referenced")
                    for abi in ("arm64-v8a", "armeabi-v7a", "x86_64"):
                        if abi in raw:
                            facts["target_architectures"].append(abi)
                    if re.search(
                        r"""(?:id\s*[( ]\s*|apply plugin:\s*)['"]com\.android\.(?:application|library)['"]""",
                        raw,
                    ):
                        langs.add("Android")
                        target = "apk"
                        need(source, ["android-sdk"])
                elif lang == ".NET":
                    need(
                        source,
                        ["dotnet"],
                        obj.get("sdk", {}).get("version")
                        if fmt == "global.json"
                        else None,
                    )
                elif lang == "Docker":
                    need(source, ["docker"])
                if target:
                    targets.add(target)
                if target == "apk":
                    targets.add("aab")
                languages.update(langs)
                manifests.append({"path": source, "format": fmt, "status": "OBSERVED"})
            except (
                ValueError,
                OSError,
                UnicodeError,
                AttributeError,
                TypeError,
                KeyError,
                ElementTree.ParseError,
                RecursionError,
            ):
                manifests.append({"path": source, "format": fmt, "status": "UNKNOWN"})
                limitations.append("Manifest unreadable or unsupported: " + source)
    if dirs:
        limitations.append("Directory budget reached")
    return dict(
        root=str(root),
        manifests=manifests,
        languages=sorted(languages),
        targets=sorted(targets),
        requirements=requirements,
        details={k: sorted(set(v)) for k, v in facts.items()},
        limitations=limitations,
        scope="Selected root, up to three directory levels, 80 directories, 256 entries each and 256 KiB per manifest",
    )


def match_version(version, spec, provider):
    if not spec:
        return True
    if not version:
        return None
    if provider == "python":
        from packaging.specifiers import InvalidSpecifier, SpecifierSet
        from packaging.version import InvalidVersion

        try:
            return SpecifierSet(spec).contains(version)
        except (InvalidVersion, InvalidSpecifier):
            return None
    if not re.fullmatch(r"\d+(?:\.\d+){0,3}(?:(?:a|b|rc)\d+)?", version):
        return None
    return python_version_satisfies(version, spec)


def evaluate(req, providers, runtimes, when, host, android=None):
    ids = req["providers"]
    evidence = []
    spec = req["version_range"]
    for i in ids:
        row = providers[i]
        if i == "android-sdk" and spec and android:
            for sdk in android["sdks"]:
                for level in sdk["platforms"]:
                    if re.fullmatch(r"android-\d+(?:\.\d+)?", level):
                        version = level[8:]
                        evidence.append(
                            dict(
                                provider=i,
                                path=sdk["root"],
                                version=version,
                                architecture=None,
                                selected_by=sdk["selected_by"],
                                version_match=match_version(version, spec, i),
                            )
                        )
        elif i == "python" and runtimes:
            for runtime in runtimes:
                if runtime["kind"] == "ALIAS":
                    continue
                versions = [runtime["version"]]
                if req["package"]:
                    versions = [
                        p["version"]
                        for p in runtime["packages"]
                        if p["name"] == req["package"]
                    ]
                for version in versions:
                    evidence.append(
                        {
                            "provider": i,
                            "path": runtime["path"],
                            "version": version,
                            "architecture": runtime["architecture"],
                            "version_match": match_version(version, spec, i),
                        }
                    )
        elif row["presence"] == "PRESENT" and row["resolution"] != "ALIAS":
            for candidate in row["locations"] or [row]:
                if candidate.get("alias"):
                    continue
                version = (
                    row["version"]
                    if candidate.get("path") == row["path"]
                    else candidate.get("version")
                )
                evidence.append(
                    {
                        "provider": i,
                        "path": candidate.get("path"),
                        "version": version,
                        "architecture": candidate.get("architecture"),
                        "version_match": match_version(version, spec, i),
                    }
                )
    matches = [e["version_match"] for e in evidence]
    state = (
        "COMPATIBLE"
        if True in matches
        else "INCOMPATIBLE"
        if matches and all(x is False for x in matches)
        else "UNKNOWN"
    )
    return {
        **req,
        "id": "provider-range/" + ("+".join(ids)),
        "platform": host,
        "observed_at": when,
        "compatibility": state,
        "evidence": evidence,
        "verification_scope": "provider and declared version only",
        "explanation": {
            "COMPATIBLE": "At least one observed candidate satisfies this provider rule.",
            "INCOMPATIBLE": "Every observed version falls outside the declared range.",
            "UNKNOWN": "The observed providers, version or range are insufficient.",
        }[state],
        "limitations": [
            "Individual rules may resolve to different interpreters. Build, ABI and runtime tests are separate."
        ],
    }


def preflight(target, project, rows, rules, resources, budget=None):
    if target not in TARGETS:
        raise ValueError("Unsupported production target")
    groups = list(TARGETS[target])
    if target == "exe" and "Python" not in project["languages"]:
        if "Rust" in project["languages"]:
            groups = list(TARGETS["rust-native"])
        elif ".NET" in project["languages"]:
            groups = [("dotnet",)]
        elif "C/C++" in project["languages"]:
            groups = [("cl", "clang", "gcc")]
    if (
        target == "native-library"
        and "Rust" in project["languages"]
        and "C/C++" not in project["languages"]
    ):
        groups = [("rustc",), ("cargo",)]
    if target == "zip":
        groups = [("python", "pwsh")]
    if target in ("apk", "aab") and "flutter" in project["targets"]:
        groups.append(("flutter",))
    if target == "rust-native" and os_is_windows():
        groups = groups + [("cl", "gcc", "clang")]
    static_web = (
        target == "web"
        and "HTML" in project["languages"]
        and "JavaScript" not in project["languages"]
    )
    if static_web:
        groups = []
    checks = []
    for group in groups:
        present = [
            rows[i]
            for i in group
            if rows[i]["presence"] == "PRESENT" and rows[i]["resolution"] != "ALIAS"
        ]
        healthy = [r for r in present if r["execution_health"] == "HEALTHY"]
        untested = [
            r for r in present if r["execution_health"] in ("UNKNOWN", "NOT_TESTED")
        ]
        selected = (healthy or untested or present or [None])[0]
        state = (
            "BLOCKED"
            if not present
            and all(rows[i]["presence"] == "NOT_FOUND_IN_SCOPE" for i in group)
            else "UNKNOWN"
        )
        if selected:
            state = (
                "BLOCKED"
                if not healthy and not untested
                else "READY_WITH_CONTEXT"
                if selected["resolution"] == "NOT_ON_PATH"
                else "READY"
                if healthy
                else "UNKNOWN"
            )
        checks.append(
            dict(
                alternatives=list(group),
                status=state,
                selected=selected["id"] if selected else None,
                version=selected["version"] if selected else None,
                architecture=selected["architecture"] if selected else None,
            )
        )
    if target in ("apk", "aab") and any(
        r["providers"] == ["android-sdk"] and r["version_range"] for r in rules
    ):
        for r in rules:
            if r["providers"] != ["android-sdk"] or not r["version_range"]:
                continue
            compatible = [x for x in r["evidence"] if x["version_match"]]
            active = [x for x in r["evidence"] if x.get("selected_by")]
            if compatible and active and not any(x["version_match"] for x in active):
                checks.append(
                    dict(
                        alternatives=["android-sdk"],
                        selected="android-sdk",
                        status="READY_WITH_CONTEXT",
                        version=r["version_range"],
                        architecture=None,
                        reason="Select the SDK containing the declared compile platform.",
                    )
                )
    relevant = [
        r
        for r in rules
        if r["project_relevance"] == "REQUIRED"
        and (set(r["providers"]) & {i for group in groups for i in group})
    ]
    if target in ("whl", "exe") and ("python",) in groups:
        python_rules = [r for r in relevant if r["providers"] == ["python"]]
        candidates = [
            {e["path"] for e in r["evidence"] if e["version_match"] is True}
            for r in python_rules
        ]
        if len(candidates) > 1 and not set.intersection(*candidates):
            checks.append(
                dict(
                    alternatives=["python"],
                    status="UNKNOWN",
                    selected=None,
                    version=None,
                    architecture=None,
                    reason="One interpreter must satisfy all required Python ranges and packages.",
                )
            )
    workload = "UNKNOWN"
    if budget is not None and resources.get("workspace_free_bytes") is not None:
        workload = (
            "INSUFFICIENT" if budget > resources["workspace_free_bytes"] else "FEASIBLE"
        )
    states = {c["status"] for c in checks}
    status = (
        "BLOCKED"
        if "BLOCKED" in states
        or any(r["compatibility"] == "INCOMPATIBLE" for r in relevant)
        else "CONSTRAINED"
        if workload == "INSUFFICIENT"
        else "UNKNOWN"
        if "UNKNOWN" in states or any(r["compatibility"] == "UNKNOWN" for r in relevant)
        else "READY_WITH_CONTEXT"
        if "READY_WITH_CONTEXT" in states
        else "READY"
    )
    return dict(
        target=target,
        status="NOT_REQUIRED" if static_web else status,
        explanation="Static HTML entry point observed. No build tool is declared; verify in a browser."
        if static_web
        else "Assessment covers the listed provider groups and project constraints.",
        checks=checks,
        rules=[r["id"] for r in relevant],
        resource_feasibility=workload,
        required_workspace_bytes=budget,
        signing="Verify signing configuration for release"
        if target in ("exe", "msi", "apk", "aab")
        else "NOT_REQUIRED",
        required_tests=[
            "Build the selected target in the intended environment",
            "Install or execute the resulting artifact in isolation",
        ],
        verification="NOT_TESTED",
        limitations=[
            "Readiness covers listed prerequisites. A successful build requires a separate workload test."
        ],
    )


def os_is_windows():
    import os

    return os.name == "nt"
