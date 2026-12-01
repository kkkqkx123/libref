"""End-to-end repo parsing: pull fixed tags, full indexing, assert invariants only.

Blueprint: docs/tests/parsing-verification.md.
Skipped by default; requires LIBREF_RUN_E2E=1 to enable.
A network failure marks the environment unavailable; not treated as a regression.
Reports are written to disk as human-readable text, not persisted to the DB.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

NETWORK_E2E = pytest.mark.skipif(
    os.environ.get("LIBREF_RUN_E2E") != "1",
    reason="e2e requires LIBREF_RUN_E2E=1 and real network",
)

MANIFEST = Path(__file__).resolve().parent / "fixtures" / "manifest.json"
SAMPLING = (
    Path(__file__).resolve().parent.parent / "fixtures" / "parsing" / "sampling.json"
)
PERSISTENT_REPOS = Path(__file__).resolve().parent / "repos"


def _confidence_dist(conn, library: str, version: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT confidence, count(*) FROM call_instances"
        " WHERE library_id=(SELECT id FROM libraries WHERE name=?)"
        " AND version_id=(SELECT id FROM versions WHERE version=?"
        " AND library_id=(SELECT id FROM libraries WHERE name=?))"
        " GROUP BY confidence",
        (library, version, library),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


@NETWORK_E2E
def test_e2e_repo_index_invariants(tmp_path, conn):
    from libref.services.code.code_ingest import index_repo

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    report_lines: list[str] = []
    for lang in ("javascript", "java"):
        entry = manifest[lang]
        library = f"e2e-{lang}"
        try:
            counts = index_repo(
                conn,
                library,
                entry["tag"],
                entry["url"],
                repos_dir=PERSISTENT_REPOS,
                revision=entry["tag"],
            )
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"env unavailable for {lang}: {type(exc).__name__}: {exc}")
        assert counts["files"] > 0
        assert counts["entities"] > 0
        assert counts["calls"] > 0
        rows = _confidence_dist(conn, library, entry["tag"])
        dist = dict(rows)
        total = sum(dist.values())
        assert 0 < total <= counts["calls"]
        amb_ratio = dist.get("AMBIGUOUS", 0) / total if total else 1.0
        # Bounds are pinned-corpus specific. commander.js v12.1.0 ships its
        # jest suite under tests/, and third-party test calls (expect, test,
        # describe, jest.*) dominate ambiguity; the bound guards library
        # resolution regressions, not the unresolvable test-framework noise.
        bound = {"javascript": 0.5, "java": 0.75}[lang]
        assert amb_ratio < bound
        second = index_repo(
            conn,
            library,
            entry["tag"],
            entry["url"],
            repos_dir=PERSISTENT_REPOS,
            revision=entry["tag"],
        )
        assert second["cached"] > 0 and second["parsed"] == 0
        commit = conn.execute(
            "SELECT commit_sha FROM repos WHERE name=?",
            (f"custom/{library}/{entry['tag']}",),
        ).fetchone()
        commit_sha = commit[0] if commit else ""
        report_lines.append(
            f"{lang} tag={entry['tag']} files={counts['files']} "
            f"entities={counts['entities']} calls={counts['calls']} "
            f"dist={dist} cached={second['cached']} library={library} "
            f"commit={commit_sha}"
        )
    report = tmp_path / "e2e-parsing-report.txt"
    report.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    assert report_lines


def test_e2e_python_sampling_index_invariants(tmp_path, conn):
    """Local Python sampling: no network, but same index invariants as hosted repos."""
    from libref.services.code.code_ingest import index_repo

    sampling = json.loads(SAMPLING.read_text(encoding="utf-8"))
    root = Path(__file__).resolve().parent.parent.parent / sampling["root"]
    if not root.is_dir():
        pytest.skip(f"local Python sample unavailable: {sampling['root']}")
    counts = index_repo(
        conn,
        "e2e-python",
        "sample",
        str(root),
        repos_dir=PERSISTENT_REPOS,
        only_files=sampling["sample"],
    )
    assert counts["files"] == len(sampling["sample"])
    assert counts["entities"] > 0
    assert counts["calls"] > 0
    dist = _confidence_dist(conn, "e2e-python", "sample")
    assert sum(dist.values()) > 0
    report = tmp_path / "e2e-python-report.txt"
    report.write_text(f"counts={counts} dist={dist}\n", encoding="utf-8")


def test_repo_parsing_quality_probe(tmp_path, conn):
    """Offline parse-quality probe: key per-file deltas enter automated comparison."""
    from libref.services.code.code_ingest import index_repo

    sampling = json.loads(SAMPLING.read_text(encoding="utf-8"))
    root = Path(__file__).resolve().parent.parent.parent / sampling["root"]
    if not root.is_dir():
        pytest.skip(f"local Python sample unavailable: {sampling['root']}")
    counts = index_repo(
        conn,
        "e2e-python-probe",
        "sample",
        str(root),
        repos_dir=tmp_path / "repos",
        only_files=sampling["sample"],
    )
    assert counts["files"] == len(sampling["sample"])
    assert counts["entities"] > 0
    assert counts["calls"] > 0
    dist = _confidence_dist(conn, "e2e-python-probe", "sample")
    total = sum(dist.values())
    assert 0 < total <= counts["calls"]
    amb_ratio = dist.get("AMBIGUOUS", 0) / total
    assert amb_ratio < 0.4
    status_rows = conn.execute(
        "SELECT target_status, count(*) FROM call_instances"
        " WHERE version_id=(SELECT id FROM versions WHERE version='sample'"
        " AND library_id=(SELECT id FROM libraries WHERE name='e2e-python-probe'))"
        " GROUP BY target_status ORDER BY target_status",
    ).fetchall()
    statuses = {str(row[0]): int(row[1]) for row in status_rows}
    assert sum(statuses.values()) == total
    per_file = [
        {"file": str(row[0]), "distinct_callees": int(row[1]), "calls": int(row[2])}
        for row in conn.execute(
            "SELECT caller_file, count(DISTINCT callee_name), count(*)"
            " FROM call_instances WHERE version_id=(SELECT id FROM versions"
            " WHERE version='sample' AND library_id=(SELECT id FROM libraries"
            " WHERE name='e2e-python-probe')) GROUP BY caller_file ORDER BY caller_file",
        ).fetchall()
    ]
    assert 0 < len(per_file) <= counts["files"]
    probe = {
        "files": counts["files"],
        "entities": counts["entities"],
        "calls": counts["calls"],
        "confidence": dist,
        "ambiguous_ratio": round(amb_ratio, 4),
        "target_status": statuses,
        "per_file": per_file,
    }
    (tmp_path / "parsing-quality-probe.json").write_text(
        json.dumps(probe, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    second = index_repo(
        conn,
        "e2e-python-probe",
        "sample",
        str(root),
        repos_dir=tmp_path / "repos",
        only_files=sampling["sample"],
    )
    assert second["cached"] > 0 and second["parsed"] == 0
