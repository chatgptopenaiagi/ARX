"""Deterministic comparisons against declarations in one saved project observation."""

from .projects import match_version


def forecast(report, subject, version, architecture=None, workspace_bytes=None):
    if workspace_bytes is not None and workspace_bytes < 0:
        raise ValueError("Expected a nonnegative peak workspace budget")
    package = subject not in report["providers"]
    observed = report["providers"].get(subject)
    if package:
        observed = [
            {"interpreter": r.get("path"), "version": p["version"]}
            for r in report["python_environments"]
            for p in r.get("packages", [])
            if p["name"] == subject
        ]
    affected = []
    for rule in report["compatibility"]:
        if package and rule.get("package") != subject:
            continue
        if not package and (
            subject not in rule.get("providers", []) or rule.get("package")
        ):
            continue
        affected.append(
            {
                "source": rule["source"],
                "constraint": rule["version_range"],
                "relevance": rule["project_relevance"],
                "matches": match_version(
                    version, rule["version_range"], "python" if package else subject
                )
                if rule["version_range"]
                else None,
            }
        )
    if package and not observed and not affected:
        raise ValueError("Package or provider is outside the observation")
    known = [
        r for r in affected if r["matches"] is False and r["relevance"] == "REQUIRED"
    ]
    risks = []
    if any(r["matches"] is False and r["relevance"] != "REQUIRED" for r in affected):
        risks.append("A proposed version conflicts with an optional dependency range.")
    facts = (report.get("project") or {}).get("details", {})
    archs = facts.get("target_architectures", [])
    aliases = {"x64": "x86_64", "arm64": "arm64-v8a", "x86": "x86"}
    if architecture and archs and aliases.get(architecture, architecture) not in archs:
        risks.append(
            "The proposed architecture differs from the declared build targets. Verify cross-compilation and the native payload."
        )
    free = report["resources"].get("workspace_free_bytes")
    if workspace_bytes is not None and isinstance(free, int) and workspace_bytes > free:
        known.append(
            {
                "constraint": "workspace bytes",
                "required": workspace_bytes,
                "available": free,
                "matches": False,
            }
        )
    if subject in ("python", "nvcc", "javac", "gradle", "rustc") and affected:
        risks.append(
            "Recheck native dependencies and build-tool compatibility under the proposed selection."
        )
    return {
        "observed": observed,
        "proposal": {
            "subject": subject,
            "version": version,
            "architecture": architecture,
            "workspace_bytes": workspace_bytes,
        },
        "affected_requirements": affected,
        "affected_project": (report.get("project") or {}).get("root")
        if affected
        else None,
        "known_incompatibilities": known,
        "potential_risks": risks,
        "recommended_tests": [
            "Build the selected target and execute its tests in the proposed environment."
        ],
        "unknowns": [
            "Transitive dependencies, new runtime behavior and undeclared resource requirements."
        ],
    }
