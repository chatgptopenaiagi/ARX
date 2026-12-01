"""Explicit offline Windows-native smoke workload; artifacts live in a temporary directory."""

import subprocess
import tempfile
from pathlib import Path

from arx.core.models import utc_now
from .providers import version_probe


def verify_rust(report):
    rows = report["providers"]
    compiler = rows["rustc"]
    if not compiler["path"]:
        raise ValueError("No Rust compiler in the selected scope")
    version_probe(compiler)
    with tempfile.TemporaryDirectory(prefix="arx-rust-") as work:
        root = Path(work)
        source = root / "smoke.rs"
        source.write_text(
            'fn add(a:i32,b:i32)->i32{a+b}\nfn main(){println!("{}",add(20,22));}\n'
            "#[test] fn addition(){assert_eq!(add(20,22),42);}\n",
            encoding="utf-8",
        )
        steps = []
        path = compiler["path"]
        binary = root / "arx-smoke.exe"
        tests = root / "arx-tests.exe"
        for label, argv in (
            ("compile tests", [path, "--test", str(source), "-o", str(tests)]),
            ("run tests", [str(tests)]),
            ("compile executable", [path, str(source), "-o", str(binary)]),
            ("execute workload", [str(binary)]),
        ):
            try:
                p = subprocess.run(
                    argv,
                    cwd=root,
                    capture_output=True,
                    timeout=30,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                passed = p.returncode == 0 and (
                    label != "execute workload" or p.stdout.strip() == b"42"
                )
                steps.append(dict(step=label, passed=passed, exit=p.returncode))
            except (OSError, subprocess.TimeoutExpired) as exc:
                passed = False
                steps.append(dict(step=label, passed=False, error=type(exc).__name__))
            if not passed:
                break
    success = len(steps) == 4 and all(s["passed"] for s in steps)
    evidence = {
        "method": "isolated native Rust smoke workload",
        "context_id": report["process_context"]["id"],
        "platform": report["machine"]["os"],
        "observed_at": utc_now(),
        "steps": steps,
        "passed": success,
    }
    compiler["evidence"].append(evidence)
    if success:
        compiler["verification"] = "FUNCTIONALLY_VERIFIED"
        report["capabilities"]["rust"]["workload_verification"] = (
            "FUNCTIONALLY_VERIFIED"
        )
    return success


def verify_sqlite(report):
    """Test this ARX interpreter's SQLite library against an in-memory FTS5 table."""
    import sqlite3

    with __import__("contextlib").closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE sample USING fts5(text)")
            db.execute("INSERT INTO sample(text) VALUES (?)", ("engineering",))
            matched = db.execute(
                "SELECT COUNT(*) FROM sample WHERE sample MATCH ?", ("engineering",)
            ).fetchone()[0]
            status = "FUNCTIONALLY_VERIFIED" if matched == 1 else "PROBE_FAILED"
        except sqlite3.DatabaseError:
            status = "PROBE_FAILED"
    report["databases"].update(
        fts5=status,
        fts5_evidence={
            "source": "ARX interpreter SQLite library",
            "version": sqlite3.sqlite_version,
            "database": ":memory:",
            "context_id": report["process_context"]["id"],
            "observed_at": utc_now(),
        },
    )
    return status
