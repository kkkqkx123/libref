"""Read-cleanup filters, channel hints and diagnostics coverage."""

from __future__ import annotations

import pytest

from libref.services.code.code_ingest import index_repo
from libref.services.code.mining_read import MiningReadService
from libref.services.code.mining_read.views import CHANNEL_HINT
from libref.services.code.mining_refresh import mine_patterns
from tests.conftest import copy_mini_repo, make_settings

pytestmark = pytest.mark.integration


def _seed(conn, tmp_path):
    dst = copy_mini_repo(tmp_path)
    index_repo(conn, "demo", "0.1", str(dst), repos_dir=tmp_path / "repos")
    mine_patterns(conn, "demo", "0.1", minsup=2, profile="implementation")
    return MiningReadService(conn)


def test_list_patterns_support_and_length_filters(conn, tmp_path):
    svc = _seed(conn, tmp_path)
    all_rows = svc.list_patterns("demo", "0.1", profile="implementation", limit=100)
    assert all_rows
    max_support = max(r["support"] for r in all_rows)
    filtered = svc.list_patterns(
        "demo", "0.1", profile="implementation", min_support=max_support
    )
    assert filtered
    assert all(r["support"] >= max_support for r in filtered)
    assert (
        svc.list_patterns("demo", "0.1", profile="implementation", max_support=0) == []
    )
    assert svc.list_patterns("demo", "0.1", profile="implementation", min_len=10) == []
    two = svc.list_patterns(
        "demo", "0.1", profile="implementation", min_len=2, max_len=2, limit=100
    )
    assert all(len(r["pattern"]) == 2 for r in two)
    excluded = svc.list_patterns(
        "demo", "0.1", profile="implementation", exclude=["numpy.array"], limit=100
    )
    assert all("numpy.array" not in r["pattern"] for r in excluded)


def test_pattern_evidence_file_and_hit_filters(conn, tmp_path):
    svc = _seed(conn, tmp_path)
    patterns = svc.list_patterns(
        "demo", "0.1", containing=["numpy.array"], profile="implementation"
    )
    assert patterns
    target = patterns[0]["pattern"]
    full = svc.pattern_evidence(
        target, "demo", "0.1", limit=10, profile="implementation"
    )
    assert full
    by_file = svc.pattern_evidence(
        target,
        "demo",
        "0.1",
        limit=10,
        file=full[0]["caller_file"],
        profile="implementation",
    )
    assert by_file
    assert all(g["caller_file"] == full[0]["caller_file"] for g in by_file)
    assert (
        svc.pattern_evidence(
            target,
            "demo",
            "0.1",
            limit=10,
            file="no/such/file.py",
            profile="implementation",
        )
        == []
    )
    assert (
        svc.pattern_evidence(
            target, "demo", "0.1", limit=10, min_hits=100, profile="implementation"
        )
        == []
    )
    assert (
        svc.pattern_evidence(
            target,
            "demo",
            "0.1",
            limit=10,
            confidence=["NO-SUCH-CONFIDENCE"],
            profile="implementation",
        )
        == []
    )
    seen_confidence = full[0]["calls"][0]["confidence"]
    by_confidence = svc.pattern_evidence(
        target,
        "demo",
        "0.1",
        limit=10,
        confidence=seen_confidence,
        profile="implementation",
    )
    assert by_confidence
    assert all(
        all(c["confidence"] == seen_confidence for c in g["calls"])
        for g in by_confidence
    )


def test_labels_support_persisted_and_filtered(conn, tmp_path, monkeypatch):
    svc = _seed(conn, tmp_path)
    import asyncio

    async def fake_chat(messages):
        _ = messages
        return (
            '{"name": "n", "summary": "s", "category_path": ["cat-a"], '
            '"workflow": "wf-a", "related_apis": []}'
        )

    settings = make_settings(
        monkeypatch, tmp_path, induction_enabled=True, induction_topn=2
    )
    from libref.services.code.mining_refresh import induce_labels

    out = asyncio.run(
        induce_labels(
            conn, settings, "demo", "0.1", profile="implementation", chat=fake_chat
        )
    )
    assert out["labeled"] >= 1
    by_support = svc.list_labels(
        "demo", "0.1", profile="implementation", order_by_support=True, limit=10
    )
    assert by_support
    assert all("support" in r for r in by_support)
    assert any(int(r["support"]) > 0 for r in by_support)
    assert svc.list_labels("demo", "0.1", profile="implementation", category="cat-a")
    assert (
        svc.list_labels("demo", "0.1", profile="implementation", category="no-such-cat")
        == []
    )
    assert svc.list_labels("demo", "0.1", profile="implementation", workflow="wf-a")
    assert (
        svc.list_labels("demo", "0.1", profile="implementation", workflow="no-such-wf")
        == []
    )
    peak = max(int(r["support"]) for r in by_support)
    assert svc.list_labels("demo", "0.1", profile="implementation", min_support=peak)
    assert (
        svc.list_labels("demo", "0.1", profile="implementation", min_support=peak + 1)
        == []
    )
    assert svc.pattern_insight(
        "labels",
        library="demo",
        version="0.1",
        profile="implementation",
        min_support=peak,
    )
    assert (
        svc.pattern_insight(
            "labels",
            library="demo",
            version="0.1",
            profile="implementation",
            min_support=peak + 1,
        )
        == []
    )


def test_tree_and_facet_thresholds(conn, tmp_path):
    svc = _seed(conn, tmp_path)
    trees = svc.feature_tree("demo", "0.1", profile="implementation", limit=100)
    assert trees
    max_calls = max(int(r["calls"]) for r in trees)
    assert (
        svc.feature_tree(
            "demo", "0.1", profile="implementation", min_calls=max_calls + 1
        )
        == []
    )
    assert svc.feature_tree(
        "demo", "0.1", profile="implementation", min_calls=max_calls
    )
    facets = svc.list_facets("demo", "0.1", profile="implementation", limit=100)
    assert facets
    max_facet_calls = max(int(r["calls"]) for r in facets)
    assert (
        svc.list_facets(
            "demo",
            "0.1",
            profile="implementation",
            min_calls=max_facet_calls + 1,
        )
        == []
    )
    owned = svc.list_facets(
        "demo", "0.1", api="numpy", profile="implementation", limit=100
    )
    assert owned
    assert all(
        str(r["value"]).startswith("numpy.") or "numpy" in str(r["value"])
        for r in owned
    )


def test_diagnostics_split_and_channel_hint(conn, tmp_path):
    svc = _seed(conn, tmp_path)
    health = svc.mining_health("demo", "0.1", profile="implementation")
    assert "reusability" in health
    assert "sampling" in health
    assert "macro_coverage" not in health
    diagnostics = svc.mining_diagnostics("demo", "0.1", profile="implementation")
    assert "macro_coverage" in diagnostics
    assert "facet_counts" in diagnostics
    with pytest.raises(ValueError, match="document retrieval"):
        svc.pattern_insight("evidence", pattern=None, library="demo", version="0.1")
    with pytest.raises(ValueError, match="document retrieval"):
        svc.api_insight("related", api=None, library="demo", version="0.1")
    assert "document retrieval" in CHANNEL_HINT
    assert svc.pattern_insight(
        "diagnostics", library="demo", version="0.1", profile="implementation"
    )


def test_purge_clears_profile_derived_tables(conn, tmp_path):
    from libref.services.ops.retention import purge_version

    _seed(conn, tmp_path)
    version_id = conn.execute(
        "SELECT v.id FROM versions v JOIN libraries l ON l.id = v.library_id"
        " WHERE l.name=? AND v.version=?",
        ("demo", "0.1"),
    ).fetchone()[0]
    present = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    ]
    derived = [
        table
        for table in (
            "seq_patterns",
            "feature_nodes",
            "api_clusters",
            "pattern_labels",
            "cluster_labels",
            "feature_facets",
            "code_sources",
            "mining_profiles",
        )
        if table in present
    ]
    assert derived
    assert any(
        conn.execute(
            f"SELECT count(*) FROM {table} WHERE version_id=?", (version_id,)
        ).fetchone()[0]
        > 0
        for table in derived
    )
    purge_version(
        conn,
        "demo",
        "0.1",
        repos_dir=tmp_path / "repos",
        snapshot_root=tmp_path / "snaps",
    )
    for table in derived:
        assert (
            conn.execute(
                f"SELECT count(*) FROM {table} WHERE version_id=?", (version_id,)
            ).fetchone()[0]
            == 0
        )
