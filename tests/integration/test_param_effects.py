"""Parameter effects on persisted mining output with a minimal call set.

Uses a directly seeded call table so the checks stay fast and independent of
repository cloning. Each case pins one monotone direction used by calibration.
"""

from __future__ import annotations

import json

import pytest

from libref.services.code.mining_read import MiningReadService
from libref.services.code.mining_refresh import mine_patterns
from libref.services.registry.libraries import LibraryService

pytestmark = pytest.mark.integration


def _seed_calls(conn, rows):
    library_id, version_id = LibraryService(conn).ensure_library_version("demo", "t")
    from libref.services.code.usage_sources import register_source

    existing = conn.execute(
        "SELECT id FROM code_sources WHERE version_id=? AND source_role='implementation'"
        " ORDER BY id LIMIT 1",
        (version_id,),
    ).fetchone()
    source_id = (
        int(existing[0])
        if existing is not None
        else register_source(
            conn,
            version_id=version_id,
            source_key="seeded:implementation",
            source_role="implementation",
        )
    )
    for i, (callee, path, caller, line, order, start) in enumerate(rows):
        scope = f"{path}\0{caller or ''}"
        conn.execute(
            "INSERT INTO call_instances(call_uid, callee_name, args, repo,"
            " caller_file, line_start, line_end, confidence,"
            " library_id, version_id, caller, call_order, start_byte, scope,"
            " source_id, sample_id, source_role, in_target_api)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"uid-{i}",
                callee,
                json.dumps([]),
                "r",
                path,
                line,
                line,
                "INFERRED",
                library_id,
                version_id,
                caller,
                order,
                start,
                scope,
                source_id,
                f"{path}::{caller}" if caller else path,
                "implementation",
                1,
            ),
        )
    conn.commit()


def _patterns(conn, **kwargs):
    kwargs.setdefault("profile", "implementation")
    return mine_patterns(conn, "demo", "t", **kwargs)


def test_minsup_raises_yields_fewer_patterns(conn, monkeypatch, tmp_path) -> None:
    _seed_calls(
        conn,
        [
            ("p.a", "f1.py", "f", 1, 1, 10),
            ("p.b", "f1.py", "f", 2, 2, 20),
            ("p.a", "f2.py", "g", 1, 1, 10),
            ("p.b", "f2.py", "g", 2, 2, 20),
            ("p.a", "f3.py", "h", 1, 1, 10),
            ("p.b", "f3.py", "h", 2, 2, 20),
            ("p.a", "f4.py", "i", 1, 1, 10),
        ],
    )
    low = _patterns(conn, minsup=2)
    high = _patterns(conn, minsup=4)
    assert len(low) >= len(high)
    assert ["p.a", "p.b"] in [r["pattern"] for r in low]
    assert ["p.a", "p.b"] not in [r["pattern"] for r in high]


def test_minlen_filters_short_patterns(conn, monkeypatch, tmp_path) -> None:
    _seed_calls(
        conn,
        [
            ("p.a", "f1.py", "f", 1, 1, 10),
            ("p.b", "f1.py", "f", 2, 2, 20),
            ("p.a", "f2.py", "g", 1, 1, 10),
            ("p.b", "f2.py", "g", 2, 2, 20),
        ],
    )
    short_ok = _patterns(conn, minsup=2, minlen=2)
    assert ["p.a", "p.b"] in [r["pattern"] for r in short_ok]
    long_only = _patterns(conn, minsup=2, minlen=3)
    assert long_only == []


def test_cluster_threshold_is_monotone_in_db(conn, monkeypatch, tmp_path) -> None:
    _seed_calls(
        conn,
        [
            ("m.a", "s1.py", "f", 1, 1, 10),
            ("m.b", "s1.py", "f", 2, 2, 20),
            ("m.a", "s2.py", "g", 1, 1, 10),
            ("m.b", "s2.py", "g", 2, 2, 20),
            ("m.a", "s3.py", "h", 1, 1, 10),
            ("m.b", "s3.py", "h", 2, 2, 20),
            ("m.a", "s4.py", "i", 1, 1, 10),
            ("m.b", "s4.py", "i", 2, 2, 20),
            ("m.a", "s5.py", "j", 1, 1, 10),
            ("m.c", "s5.py", "j", 2, 2, 20),
            ("m.a", "s6.py", "k", 1, 1, 10),
            ("m.c", "s6.py", "k", 2, 2, 20),
        ],
    )
    svc = MiningReadService(conn)
    _patterns(conn, minsup=2, cluster_threshold=0.05)
    loose = svc.api_clusters("demo", "t", profile="implementation")
    _patterns(conn, minsup=2, cluster_threshold=0.95)
    tight = svc.api_clusters("demo", "t", profile="implementation")
    assert len(loose) >= len(tight)
    assert any({"m.a", "m.c", "m.b"} <= set(g.get("members", [])) for g in loose)
    assert tight == []
