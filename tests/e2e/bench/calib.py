"""Prepare the mining-weight calibration database from the frozen benchmark.

The frozen library (`data/bench.db`) never moves: this script copies it to
`data-calib/bench.db` and, on the copy only, runs document-snippet ingestion
plus `usage` mining and derived refresh for every docs fixture. The copy then
carries the doc-side `usage` patterns the sweep measures, while the frozen
library stays byte-identical for pins and gates.

Usage:
    uv run python -m tests.e2e.bench.calib --source data/bench.db --out data-calib
    uv run python -m tests.e2e.bench.calib --source data/bench.db --out /tmp/gold-src --only gradle/docs

The `--only` filter enriches a single fixture: the graph-gold source is one
such copy, built without paying for the other eight documentation corpora.

The output holds `bench.db` and `calib-report.json` only: both are ignored,
and sweep/evaluate read the frozen `manifest.json` identity map via `--manifest`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DATA_CALIB = HERE / "data-calib"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="build the calibration database")
    parser.add_argument("--source", default=str(DATA / "bench.db"))
    parser.add_argument("--out", default=str(DATA_CALIB))
    parser.add_argument(
        "--only",
        action="append",
        default=None,
        help="enrich one fixture id only, e.g. gradle/docs (repeatable)",
    )
    return parser.parse_args()


def build_calib(
    source_db: Path,
    out_dir: Path,
    names: list[str] | None = None,
) -> dict[str, Any]:
    """Copy the frozen library and run doc-snippet usage mining on the copy."""
    from libref.db import open_db
    from libref.services.code.mining_refresh import mine_patterns
    from libref.services.docs.feature_refresh import refresh_doc_features
    from tests.e2e.bench import archive as bench_archive
    from tests.e2e.bench.evaluate_doc_features import (
        _bind_entity_source,
        _ingest_code_blocks,
    )
    from tests.e2e.bench.fakes import bench_settings

    if not source_db.is_file():
        raise SystemExit(f"frozen library is missing: {source_db}")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_db = out_dir / "bench.db"
    shutil.copy2(source_db, out_db)
    settings = bench_settings(out_db)
    conn = open_db(out_db)
    started = time.monotonic()
    details: dict[str, Any] = {}
    try:
        entries = bench_archive.select(names)
        by_id = {bench_archive.fixture_id(e): e for e in entries}
        manifest = json.loads((source_db.parent / "manifest.json").read_text())
        for name, entry in by_id.items():
            if entry.get("kind") != "docs":
                continue
            info = dict(manifest["fixtures"][name])
            _bind_entity_source(conn, entry, info)
            version_row = conn.execute(
                "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
                " WHERE l.name=? AND l.ecosystem=? AND v.version=?",
                (info["library"], info["ecosystem"], info["version"]),
            ).fetchone()
            if version_row is None:
                continue
            version_id = int(version_row[0])
            sourced = _ingest_code_blocks(conn, entry, info, version_id, settings)
            patterns = mine_patterns(
                conn,
                str(info["library"]),
                str(info["version"]),
                ecosystem=str(info["ecosystem"]),
                profile="usage",
            )
            counts = refresh_doc_features(
                conn,
                str(info["library"]),
                str(info["version"]),
                ecosystem=str(info["ecosystem"]),
                settings=settings,
            )
            details[name] = {
                "snippets": sourced,
                "usage_patterns": len(patterns),
                "derived": counts,
            }
        conn.commit()
    finally:
        conn.close()
    report = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_db": str(source_db),
        "only": sorted(names) if names else None,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "fixtures": details,
    }
    (out_dir / "calib-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    args = _parse_args()
    report = build_calib(Path(args.source), Path(args.out), args.only)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
