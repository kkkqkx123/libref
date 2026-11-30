#!/usr/bin/env python3
"""Rebuild graph-gold assets and run the manual reproducible test sequence.

This is a local entrypoint, not automatic CI. It never writes gold fixtures or
tracked files; derived databases, evidence and reports stay in ignored paths.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "tests" / "e2e" / "bench"
BENCH_DB = BENCH / "data" / "bench.db"
DOC_FIXTURE = BENCH / "fixtures" / "gradle" / "docs"
DERIVED_DIR = BENCH / "data" / "graph-gold"
DERIVED_DB = DERIVED_DIR / "graph-gold.db"
OUTPUTS = ROOT / "tests" / "e2e" / "outputs" / "graph-gold" / "ci"

TESTS = (
    "tests/integration/test_graph_query.py",
    "tests/integration/test_graph_cache.py",
    "tests/integration/test_graph_query_real.py",
    "tests/integration/test_graph_query_derived.py",
)
PINNED_ENV = {
    "LIBREF_GRAPH_MAX_DEPTH": "2",
    "LIBREF_GRAPH_MAX_NODES": "200",
    "LIBREF_GRAPH_MAX_FANOUT": "20",
    "LIBREF_GRAPH_PATTERN_LIMIT": "200",
    "LIBREF_GRAPH_QUERY_BUDGET": "400",
    "LIBREF_GRAPH_CACHE_ENABLED": "false",
}


def _run(label: str, command: list[str], env: dict[str, str]) -> int:
    print(f"\n== {label} ==")
    print(" ".join(command))
    result = subprocess.run(command, cwd=ROOT, env=env, check=False)
    if result.returncode != 0:
        print(f"FAIL {label}: exit={result.returncode}")
        return result.returncode
    print(f"OK {label}")
    return 0


def main() -> int:
    missing = [path for path in (BENCH_DB, DOC_FIXTURE) if not path.exists()]
    if missing:
        for path in missing:
            print(f"missing asset: {path}")
        print("run tools/ci/fetch_graph_gold_assets.py first")
        return 2

    env = dict(os.environ)
    for key in [key for key in env if key.startswith("LIBREF_GRAPH_")]:
        env.pop(key)
    env.update(PINNED_ENV)
    OUTPUTS.mkdir(parents=True, exist_ok=True)

    steps = (
        (
            "build derived database",
            [
                sys.executable,
                str(ROOT / "tools/build_graph_gold_db.py"),
                "--source-db",
                str(BENCH_DB),
                "--out-dir",
                str(DERIVED_DIR),
                "--library",
                "gradle",
                "--doc-version",
                "docs",
                "--tenant-id",
                "default",
            ],
        ),
        (
            "export evidence candidates",
            [
                sys.executable,
                str(ROOT / "tools/graph_gold_evidence.py"),
                "--db",
                str(DERIVED_DB),
                "--library",
                "gradle",
                "--version",
                "v9.9.1",
                "--out-dir",
                str(OUTPUTS.parent / "derived"),
            ],
        ),
        (
            "run graph gold tests",
            [sys.executable, "-m", "pytest", *TESTS, "-q"],
        ),
        (
            "audit code-side gold",
            [
                sys.executable,
                str(ROOT / "tools/export_graph_audit.py"),
                "--db",
                str(BENCH_DB),
                "--gold",
                str(ROOT / "tests/fixtures/graph_gold_real.json"),
                "--out",
                str(OUTPUTS / "real.json"),
                "--text",
                str(OUTPUTS / "real.md"),
                "--strict",
            ],
        ),
        (
            "audit derived gold",
            [
                sys.executable,
                str(ROOT / "tools/export_graph_audit.py"),
                "--db",
                str(DERIVED_DB),
                "--gold",
                str(ROOT / "tests/fixtures/graph_gold_derived.json"),
                "--out",
                str(OUTPUTS / "derived.json"),
                "--text",
                str(OUTPUTS / "derived.md"),
                "--strict",
            ],
        ),
    )
    for label, command in steps:
        code = _run(label, command, env)
        if code:
            return code
    print(f"\ngraph gold reports: {OUTPUTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
