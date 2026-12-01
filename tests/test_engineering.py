import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
import pytest
import jsonschema
from arx.engineering import commands, providers, reports
from arx.engineering.catalog import IDS
from arx.engineering.files import read_json
from arx.engineering.projects import evaluate, inspect, preflight
from arx.engineering.schema import contract
from arx.cli import main

FIXTURE = Path(__file__).parent / "fixtures/arx4-rust-183.json"


@pytest.fixture
def historical():
    return reports.load(FIXTURE)


@pytest.mark.parametrize(
    ("exitcode", "output", "health", "ver"),
    [
        (0, b"rustc 1.100.1", "HEALTHY", "1.100.1"),
        (1, b"could not create home directory (os error 183)", "PROBE_FAILED", None),
        (1, b"no active toolchain selected", "PROBE_FAILED", None),
        (1, b"Access is denied", "ACCESS_DENIED", None),
    ],
)
def test_proxy_presence_survives_invocation(exitcode, output, health, ver, tmp_path):
    r = providers.record("rustc")
    r.update(
        path=str(tmp_path / "rustc.exe"), presence="PRESENT", resolution="RESOLVED"
    )
    providers.version_probe(
        r,
        lambda *a, **kw: SimpleNamespace(
            returncode=exitcode, stdout=output, stderr=b""
        ),
    )
    assert (r["presence"], r["execution_health"], r["version"]) == (
        "PRESENT",
        health,
        ver,
    )
    assert r["verification"] != "FUNCTIONALLY_VERIFIED"


@pytest.mark.parametrize(
    ("failure", "state"),
    [
        (PermissionError(), "ACCESS_DENIED"),
        (subprocess.TimeoutExpired("rustc", 5), "TIMEOUT"),
    ],
)
def test_probe_failure_dimensions(failure, state, tmp_path):
    r = providers.record("cargo")
    r.update(path=str(tmp_path / "cargo.exe"), presence="PRESENT")

    def runner(*args, **kwargs):
        raise failure

    providers.version_probe(r, runner)
    assert (r["presence"], r["execution_health"]) == ("PRESENT", state)


def test_scoped_roots_aliases_and_cross_context(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    bindir = home / ".cargo/bin"
    bindir.mkdir(parents=True)
    (bindir / ("rustc.exe" if providers.os.name == "nt" else "rustc")).touch()
    external = tmp_path / "portable"
    external.mkdir()
    ext = ".exe" if providers.os.name == "nt" else ""
    (external / ("magick" + ext)).touch()
    monkeypatch.setattr(providers, "python_registry", lambda: [])
    ctx = {"path": [], "environment": {"USERPROFILE": str(home)}}
    rows, *_ = providers.inventory(ctx, roots=(external,), scope="deep")
    assert rows["rustc"]["presence"] == "PRESENT"
    assert rows["rustc"]["resolution"] == "NOT_ON_PATH"
    assert rows["cargo"]["presence"] == "NOT_FOUND_IN_SCOPE"
    assert rows["imagemagick"]["presence"] == "PRESENT"
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "different"))
    a = providers.context()
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "second"))
    assert a["id"] != providers.context()["id"]


def test_rust_target_inventory_never_claims_device_execution(tmp_path):
    target = tmp_path / "toolchains/stable/lib/rustlib/aarch64-linux-android/lib"
    target.mkdir(parents=True)
    _, _, _, android, _, _ = providers.inventory(
        {"path": [], "environment": {"RUSTUP_HOME": str(tmp_path)}}
    )
    assert android["rust_targets"] == [
        dict(
            toolchain="stable",
            target="aarch64-linux-android",
            presence="PRESENT",
            physical_runtime="NOT_TESTED",
        )
    ]


def test_interpreter_isolation_and_no_package_import(tmp_path):
    rows = []
    for tag in ("313", "315"):
        root = tmp_path / tag
        site = root / "Lib/site-packages"
        site.mkdir(parents=True)
        (root / "python.exe").touch()
        (root / ("python" + tag + ".dll")).touch()
        if tag == "313":
            (site / "torch-9.0.dist-info").mkdir()
        rows.append(providers.python_metadata(root / "python.exe"))
    assert (
        rows[0]["packages"][0]["import_health"] == "NOT_TESTED"
        and not rows[1]["packages"]
    )
    assert rows[0]["version"] == "3.13" and rows[1]["version"] == "3.15"
    for r in rows:
        r["architecture"] = "x64"
    assert (
        commands.wheel_check("demo-1-cp313-cp313-win_amd64.whl", rows[0])[
            "compatibility"
        ]
        == "COMPATIBLE"
    )
    assert (
        commands.wheel_check("demo-1-cp313-cp313-win32.whl", rows[0])["compatibility"]
        == "INCOMPATIBLE"
    )
    assert (
        commands.wheel_check("demo-1-cp313-cp313-win_amd64.whl", rows[1])[
            "compatibility"
        ]
        == "INCOMPATIBLE"
    )


def test_project_requirements_and_scoped_preflight(tmp_path):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname="app"\nrust-version="1.85"\n[dependencies]\npostgres="0.19"\n'
    )
    proj = inspect(tmp_path)
    assert proj["targets"] == ["rust-native"]
    assert proj["details"]["database_dependencies"] == ["postgres"]
    rows = {i: providers.record(i) for i in IDS}
    for i in ("rustc", "cargo", "cl"):
        rows[i].update(
            presence="PRESENT",
            resolution="RESOLVED",
            execution_health="HEALTHY",
            version="1.100.1",
        )
    rows["gradle"]["execution_health"] = "ACCESS_DENIED"
    rules = [
        evaluate(x, rows, [], "2026-11-30", "Windows") for x in proj["requirements"]
    ]
    report = preflight(
        "rust-native", proj, rows, rules, {"workspace_free_bytes": 100}, 50
    )
    assert report["status"] == "READY" and report["resource_feasibility"] == "FEASIBLE"
    assert (
        preflight("rust-native", proj, rows, rules, {"workspace_free_bytes": 20}, 50)[
            "status"
        ]
        == "CONSTRAINED"
    )


def test_android_static_build_information(tmp_path):
    (tmp_path / "build.gradle").write_text(
        "plugins { id 'com.android.application' }\nandroid {compileSdk 36; signingConfig signingConfigs.debug}\nthrow new Error()"
    )
    p = inspect(tmp_path)
    assert p["targets"] == ["aab", "apk"]
    assert p["details"]["android_sdk_levels"] == ["compileSdk=36"]
    assert p["details"]["signing"] == ["debug signing referenced"]


def test_legacy_contract_and_public_projection(historical, tmp_path):
    p = historical["providers"]["rustc"]
    assert (p["presence"], p["execution_health"]) == ("PRESENT", "PROBE_FAILED")
    p["evidence"].append({"value": "GPU-secretidentifier / private-account"})
    historical["machine"] = {"hostname": "private-host"}
    share = reports.public(historical)
    raw = json.dumps(share)
    assert all(
        x not in raw
        for x in (
            "private-account",
            "private-host",
            "GPU-secretidentifier",
            "USERPROFILE",
        )
    )
    jsonschema.validate(share, contract())
    assert (
        json.loads(
            (
                Path(__file__).parents[1] / "schemas/engineering-report-5.0.schema.json"
            ).read_text()
        )
        == contract()
    )
    out = tmp_path / "result.json"
    reports.export(out, historical, True)
    assert reports.load(out) == share
    with pytest.raises(FileExistsError):
        reports.export(out, historical)


def test_history_scope_controls_removal(historical):
    import copy

    other = copy.deepcopy(historical)
    other["providers"]["rustc"]["presence"] = "NOT_FOUND_IN_SCOPE"
    assert (
        reports.compare(historical, other)["provider_changes"][0]["kind"]
        == "coverage_or_context_difference"
    )
    for r in (other, historical):
        r["observation"]["coverage_id"] = "same"
        r["process_context"]["id"] = "same"
    assert (
        reports.compare(historical, other)["provider_changes"][0]["kind"]
        == "no_longer_observed_in_scope"
    )
    other["generated_at"] = None
    assert reports.compare(other, other)["provider_changes"] == []


def test_import_bounds_dry_run_and_schema(historical, tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    payload = reports.isf_export(historical)
    exchange = tmp_path / "exchange.json"
    assert reports.validate_isf(payload) == payload
    exchange.write_text(json.dumps(payload))
    assert len(reports.writer_batch(exchange)) == 2
    payload["records"].append(payload["records"][0])
    with pytest.raises(ValueError):
        reports.validate_isf(payload)
    exchange.write_text('{"a":1,"a":2}')
    with pytest.raises(ValueError):
        read_json(exchange)
    exchange.write_text("[" * 60 + "1" + "]" * 60)
    with pytest.raises(ValueError):
        read_json(exchange)
    historical["providers"]["rustc"]["path"] = "../escape"
    with pytest.raises(ValueError):
        reports.validate(historical)


def test_cli_compare_validation_and_errors(tmp_path, capsys):
    assert main(["compare", str(FIXTURE), str(FIXTURE)]) == 0
    assert not json.loads(capsys.readouterr().out)["provider_changes"]
    assert main(["verify-report", str(FIXTURE)]) == 0
    assert (
        main(["export", str(FIXTURE), "--public", "-o", str(tmp_path / "x.csv")]) == 0
    )
    assert main(["verify-report", str(tmp_path / "unavailable")]) == 2


def test_explicit_workload_evidence_is_context_bound(tmp_path, monkeypatch):
    from arx.engineering import workload

    monkeypatch.setattr(workload, "version_probe", lambda row: row)
    monkeypatch.setattr(
        workload.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b"42"),
    )
    r = {
        "providers": {"rustc": {**providers.record("rustc"), "path": "rustc.exe"}},
        "capabilities": {"rust": {}},
        "machine": {"os": {"architecture": "x64"}},
        "process_context": {"id": "fixture-context"},
    }
    assert workload.verify_rust(r)
    assert r["providers"]["rustc"]["verification"] == "FUNCTIONALLY_VERIFIED"
    assert r["providers"]["rustc"]["evidence"][-1]["context_id"] == "fixture-context"


def test_gradle_access_denied_and_static_web_build(tmp_path):
    old = {
        "schema_version": "0.1",
        "scanner": {"name": "ARX", "version": "4.0.1b1"},
        "machine": {
            "tools": {
                "gradle": {
                    "path": "%USERPROFILE%/gradle.cmd",
                    "detected": False,
                    "evidence": [{"value": "Access is denied."}],
                    "notes": ["exit 1"],
                }
            }
        },
    }
    gradle = reports.legacy(old)["providers"]["gradle"]
    assert (
        gradle["presence"] == "PRESENT"
        and gradle["execution_health"] == "ACCESS_DENIED"
    )
    (tmp_path / "index.html").write_text("<html><title>Fixture</title></html>")
    project = inspect(tmp_path)
    assert project["targets"] == ["web"]
    assert preflight("web", project, {}, [], {})["status"] == "NOT_REQUIRED"


def test_inaccessible_directory_is_a_scope_limit(monkeypatch, tmp_path):
    from arx.engineering.files import path_kind

    def denied(self, *args, **kwargs):
        raise PermissionError("fixture")

    with monkeypatch.context() as m:
        m.setattr(Path, "stat", denied)
        assert path_kind(tmp_path) == "denied"


def test_full_report_suppresses_embedded_secrets(historical, tmp_path):
    historical["machine"] = {"notes": "Bearer fakefixture", "api_key": "fakefixture"}
    out = tmp_path / "detailed.json"
    reports.export(out, historical)
    assert "fakefixture" not in out.read_text()


def test_android_compile_platform_uses_each_sdk():
    req = {
        "source": "app/build.gradle",
        "providers": ["android-sdk"],
        "version_range": "==36",
        "project_relevance": "REQUIRED",
        "package": None,
    }
    sdk = {
        "sdks": [
            {
                "root": "SDK",
                "platforms": ["android-35", "android-36"],
                "selected_by": ["ANDROID_HOME"],
            }
        ]
    }
    r = evaluate(
        req,
        {"android-sdk": providers.record("android-sdk")},
        [],
        "2026-11-30",
        "Windows",
        sdk,
    )
    assert r["compatibility"] == "COMPATIBLE"
    assert [x["version_match"] for x in r["evidence"]] == [False, True]


def test_upgrade_budget_and_fts5(historical):
    from arx.engineering.forecast import forecast
    from arx.engineering.workload import verify_sqlite

    historical["resources"]["workspace_free_bytes"] = 10
    historical["process_context"]["id"] = "synthetic"
    impact = forecast(historical, "rustc", "2.0", workspace_bytes=20)
    assert impact["known_incompatibilities"][0]["available"] == 10
    assert verify_sqlite(historical) in {"FUNCTIONALLY_VERIFIED", "PROBE_FAILED"}
    assert historical["databases"]["fts5_evidence"]["database"] == ":memory:"
