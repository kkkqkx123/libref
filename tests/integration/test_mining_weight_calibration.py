"""Mining-signal wiring checks on a hermetic synthetic corpus.

Scope: query intent gating, conditional coverage, recall expansion and intent
filters on a synthetic corpus. This file is NOT a calibration basis: parameter
values must come from the real-project benchmark
(`tests/e2e/bench/sweep.py --group mining_weight` on a rebuilt bench.db with
doc-snippet usage mining). See docs/bench/design.md.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from libref.chunking import Chunk
from libref.mining import pattern_hash
from libref.services.docs.search import SearchService
from libref.store.document_store import DocumentStore
from libref.store.retriever import HybridRetriever
from tests.conftest import make_settings, seed_library_version

pytestmark = pytest.mark.integration


class _FakeVec:
    def __init__(self, hits: list[int]) -> None:
        self._hits = hits

    def search(self, query_vec, *, k: int, version_id: int):
        return [(d, 1.0) for d in self._hits[:k]]


async def _fake_embed(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0] for _ in texts]


def _seed(conn) -> dict[str, int]:
    seed_library_version(conn)
    store = DocumentStore(conn)
    ids: dict[str, int] = {}
    bodies = {
        "pattern": (
            "quetzalhybrid numpy.array numpy.zeros workflow body",
            ["numpy.array", "numpy.zeros"],
        ),
        "companion": (
            "quetzalhybrid reference body",
            ["numpy.zeros"],
        ),
        "facet": (
            "quetzalhybrid pandas.read_csv header mode body",
            ["pandas.read_csv"],
        ),
        "plain": ("quetzalhybrid plain body text", []),
    }
    for key, (body, entities) in bodies.items():
        url = f"https://d.example/{key}.html"
        out = store.store_page(
            1,
            1,
            url,
            "stored",
            chunks=[
                Chunk(
                    url=url,
                    path="G",
                    title="G",
                    content=body,
                    sort_order=0,
                    entities=entities,
                )
            ],
            raw_content=body,
        )
        ids[key] = out.inserted_ids[0]
    from libref.services.code.usage_sources import ensure_profile

    pid = ensure_profile(conn, version_id=1, name="usage", source_ids=[])
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, weighted_support, is_closed)"
        " VALUES(1, 1, ?, ?, ?, 9, 9.0, 1)",
        (
            pid,
            json.dumps(["numpy.array", "numpy.zeros"]),
            pattern_hash(["numpy.array", "numpy.zeros"]),
        ),
    )
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, weighted_support, is_closed)"
        " VALUES(1, 1, ?, ?, ?, 1, 1.0, 1)",
        (pid, json.dumps(["unrelated.api"]), pattern_hash(["unrelated.api"])),
    )
    conn.execute(
        "INSERT INTO feature_facets(library_id, version_id, profile_id, facet,"
        " facet_key, value, calls, scopes) VALUES(1, 1, ?, 'arg_shape', ?, ?, ?, ?)",
        (pid, "arg_shape|pandas.read_csv(_)", "pandas.read_csv(_)", 20, 8),
    )
    for name in ("numpy.array", "numpy.zeros", "pandas.read_csv"):
        conn.execute(
            "INSERT INTO api_entities(version_id, library_id, qualified_name, kind)"
            " VALUES(1, 1, ?, 'function')",
            (name,),
        )
    for doc_id, name in (
        (ids["companion"], "numpy.zeros"),
        (ids["facet"], "pandas.read_csv"),
    ):
        conn.execute(
            "INSERT INTO doc_api_links(library_id, version_id, document_id,"
            " api_entity_id, match_kind, confidence)"
            " VALUES(1, 1, ?, (SELECT id FROM api_entities WHERE qualified_name=?),"
            " 'symbol', 1.0)",
            (doc_id, name),
        )
    conn.commit()
    return ids


def _search(conn, settings, vec_order, query="quetzalhybrid", **kwargs):
    vec = _FakeVec(vec_order)
    results, status = asyncio.run(
        HybridRetriever(conn, settings, vec_store=vec, embed=_fake_embed).search_async(
            query, limit=8, **kwargs
        )
    )
    return results, status


def test_noop_equals_pure_rrf(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["pattern"]]
    results, status = _search(conn, make_settings(monkeypatch, tmp_path), order)
    assert [r["id"] for r in results] == list(status["fused_order"])


def test_semantic_query_has_no_mining_bonus(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["pattern"]]
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    results, status = _search(conn, s, order, query="quetzalhybrid")
    assert [r["id"] for r in results] == list(status["fused_order"])


def test_conditional_coverage_promotes_pattern_doc(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["facet"], ids["pattern"]]
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    results, _ = _search(conn, s, order, query="quetzalhybrid numpy.array")
    assert next(r["id"] for r in results) == ids["pattern"]


def test_facet_arg_shape_never_enters_scoring(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["facet"], ids["pattern"]]
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    results, _ = _search(conn, s, order, query="quetzalhybrid pandas.read_csv")
    assert next(r["id"] for r in results) == ids["facet"]
    assert results[0]["score"] == pytest.approx(
        _search(
            conn,
            make_settings(monkeypatch, tmp_path),
            order,
            query="quetzalhybrid pandas.read_csv",
        )[0][0]["score"]
    )


def test_weak_signal_is_health_gated(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    conn.execute("DELETE FROM seq_patterns")
    conn.execute("DELETE FROM feature_facets")
    conn.commit()
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["pattern"]]
    s_off = make_settings(monkeypatch, tmp_path)
    s_on = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    assert [
        r["id"] for r in _search(conn, s_on, order, "quetzalhybrid numpy.array")[0]
    ] == [r["id"] for r in _search(conn, s_off, order, "quetzalhybrid numpy.array")[0]]


def test_usage_expansion_injects_companion_candidates(
    conn, tmp_path, monkeypatch
) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    query = "workflow numpy.array example"
    s_off = make_settings(monkeypatch, tmp_path)
    _, off_status = asyncio.run(
        SearchService(conn, s_off).search_with_mode(query, "balanced", limit=3)
    )
    assert off_status["expansion_count"] == 0
    s_on = make_settings(monkeypatch, tmp_path, usage_expansion_budget=3)
    on, status = asyncio.run(
        SearchService(conn, s_on).search_with_mode(query, "balanced", limit=3)
    )
    assert ids["companion"] in [r["id"] for r in on]
    assert ids["companion"] in status["fused_order"]


def test_usage_intent_soft_penalty_demotes_mismatching_docs(
    conn, tmp_path, monkeypatch
) -> None:
    ids = _seed(conn)
    conn.execute(
        "INSERT INTO doc_features(library_id, version_id, document_id, facet, value,"
        " tenant_id) VALUES(1, 1, ?, 'code_ratio', ?, 'default')",
        (ids["plain"], json.dumps({"kind": "ratio", "details": {"value": 0.0}})),
    )
    conn.execute(
        "INSERT INTO doc_features(library_id, version_id, document_id, facet, value,"
        " tenant_id) VALUES(1, 1, ?, 'block_type', ?, 'default')",
        (ids["pattern"], json.dumps({"kind": "example"})),
    )
    conn.execute(
        "INSERT INTO doc_features(library_id, version_id, document_id, facet, value,"
        " tenant_id) VALUES(1, 1, ?, 'deprecated', ?, 'default')",
        (ids["facet"], json.dumps({"kind": "flag", "details": {"value": 1}})),
    )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    query = "quetzalhybrid example numpy.array"
    s_off = make_settings(monkeypatch, tmp_path)
    off, _ = asyncio.run(
        SearchService(conn, s_off).search_with_mode(query, "balanced", limit=8)
    )
    assert {r["id"] for r in off} == set(ids.values())
    s_on = make_settings(monkeypatch, tmp_path, usage_intent_filters=True)
    on, _ = asyncio.run(
        SearchService(conn, s_on).search_with_mode(query, "balanced", limit=8)
    )
    assert {r["id"] for r in on} == set(ids.values())
    assert on[0]["id"] == ids["pattern"]


def test_usage_intent_requires_api_anchor(conn, tmp_path, monkeypatch) -> None:
    """Cue words alone never trigger mining-derived facet filters."""
    ids = _seed(conn)
    conn.execute(
        "INSERT INTO doc_features(library_id, version_id, document_id, facet, value,"
        " tenant_id) VALUES(1, 1, ?, 'code_ratio', ?, 'default')",
        (ids["pattern"], json.dumps({"kind": "ratio", "details": {"value": 0.5}})),
    )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    s_on = make_settings(monkeypatch, tmp_path, usage_intent_filters=True)
    results, status = asyncio.run(
        SearchService(conn, s_on).search_with_mode(
            "quetzalhybrid example", "balanced", limit=8
        )
    )
    assert {r["id"] for r in results} == set(ids.values())
    assert status["filter_survivors"] is None


def test_auto_intent_soft_penalty_never_deletes(conn, tmp_path, monkeypatch) -> None:
    """Soft intent facets demote mismatches; they never shrink the pool."""
    ids = _seed(conn)
    for doc_id in ids.values():
        conn.execute(
            "INSERT INTO doc_features(library_id, version_id, document_id, facet,"
            " value, tenant_id) VALUES(1, 1, ?, 'deprecated', ?, 'default')",
            (doc_id, json.dumps({"kind": "flag", "details": {"value": 1}})),
        )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    s_on = make_settings(monkeypatch, tmp_path, usage_intent_filters=True)
    results, status = asyncio.run(
        SearchService(conn, s_on).search_with_mode(
            "quetzalhybrid example numpy.array", "balanced", limit=3
        )
    )
    assert len(results) == 3
    assert {r["id"] for r in results} <= set(ids.values())
    assert status["filter_survivors"] is None


def test_expansion_competes_for_recall_budget_with_debug(
    conn, tmp_path, monkeypatch
) -> None:
    from libref.debug import DebugCollector

    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    settings = make_settings(monkeypatch, tmp_path, usage_expansion_budget=3)
    debug = DebugCollector(True)
    _, status = asyncio.run(
        SearchService(conn, settings).search_with_mode(
            "workflow numpy.array example", "balanced", limit=3, debug=debug
        )
    )
    assert ids["companion"] in status["fused_order"]
    assert status["expansion_count"] >= 1
    assert [e["id"] for e in status["debug"]["stages"]["expansion"]]
    assert status["filter_survivors"] is None


def test_usage_intent_filters_inert_without_doc_features(
    conn, tmp_path, monkeypatch
) -> None:
    """Intent cues must not empty a corpus that carries no derived facets."""
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    settings = make_settings(monkeypatch, tmp_path, usage_intent_filters=True)
    results, _ = asyncio.run(
        SearchService(conn, settings).search_with_mode(
            "quetzalhybrid example", "balanced", limit=8
        )
    )
    assert {r["id"] for r in results} == set(ids.values())


def test_vector_cache_reuses_embeddings_and_tracks_content(tmp_path) -> None:
    import sqlite3

    from tests.e2e.bench.fakes import SqliteVecStore

    db = tmp_path / "vec.sqlite"
    cache = tmp_path / "vec.pkl"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE documents(id INTEGER PRIMARY KEY, content TEXT,"
        " metadata TEXT, chunk_path TEXT, version_id INTEGER DEFAULT 1)"
    )
    conn.execute(
        "INSERT INTO documents(id, content, metadata) VALUES(1, 'alpha body', '{}')"
    )
    conn.commit()
    calls: list[int] = []

    class _Embedder:
        model = "test-embed"

        async def __call__(self, texts):
            calls.append(len(texts))
            return [[1.0, float(len(text))] for text in texts]

    store = SqliteVecStore(conn, _Embedder(), cache)
    assert asyncio.run(store.prepare()) == 1
    assert sum(calls) == 1
    fresh = SqliteVecStore(conn, _Embedder(), cache)
    assert asyncio.run(fresh.prepare()) == 0
    assert sum(calls) == 1
    conn.execute("UPDATE documents SET content='beta body' WHERE id=1")
    conn.commit()
    changed = SqliteVecStore(conn, _Embedder(), cache)
    assert asyncio.run(changed.prepare()) == 1
    assert sum(calls) == 2
    conn.close()


def test_mining_weight_grid_metrics(conn, tmp_path, monkeypatch) -> None:
    """Grid measured on this wiring: off / conditional coverage / with expansion+filters.

    Reports recall@3/MRR@3 per arm plus the winning order; assertions only guard
    the qualitative shape (noop keeps RRF order, conditional coverage promotes
    the anchored carrier).
    """
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    vec_order = [ids["plain"], ids["facet"], ids["pattern"]]
    variants = [
        ("off", {}),
        ("coverage", {"usage_coverage_alpha": 1.0}),
        (
            "coverage+expansion+filters",
            {
                "usage_coverage_alpha": 1.0,
                "usage_expansion_budget": 3,
                "usage_intent_filters": True,
            },
        ),
    ]
    queries = {
        "Q_pattern": ({ids["pattern"]}, "quetzalhybrid numpy.array"),
        "Q_facet": ({ids["facet"]}, "quetzalhybrid pandas.read_csv"),
    }
    print("\nvariant | query | top1 | recall@3 | MRR@3 | order")
    summary: dict[str, dict[str, float]] = {}
    for name, overrides in variants:
        settings = make_settings(monkeypatch, tmp_path, **overrides)
        rec = {"recall": [], "mrr": []}
        orders: dict[str, str] = {}
        for qname, (relevant, text) in queries.items():
            results, _ = _search(conn, settings, vec_order, query=text)
            top3 = [r["id"] for r in results[:3]]
            hit = next((i + 1 for i, doc in enumerate(top3) if doc in relevant), 0)
            rec["recall"].append(1.0 if hit else 0.0)
            rec["mrr"].append(1.0 / hit if hit else 0.0)
            orders[qname] = ",".join(
                {"pattern": "P", "facet": "F", "plain": "B"}.get(
                    next(k for k, v in ids.items() if v == d), "?"
                )
                for d in top3
            )
            print(
                f"{name} | {qname} | {orders[qname].split(',')[0]}"
                f" | {rec['recall'][-1]:.3f} | {rec['mrr'][-1]:.3f}"
                f" | {orders[qname]}"
            )
        summary[name] = {
            "recall": sum(rec["recall"]) / len(rec["recall"]),
            "mrr": sum(rec["mrr"]) / len(rec["mrr"]),
        }
    print("AVERAGE recall/MRR per variant:")
    for name, _overrides in variants:
        avg = summary[name]
        print(f"{name}: recall={avg['recall']:.3f} mrr={avg['mrr']:.3f}")
    assert summary["coverage"]["mrr"] >= summary["off"]["mrr"]


def _seed_bound_source(conn, ids: dict[str, int]) -> None:
    """Attach a code-side version whose implementation mining answers doc queries."""
    from libref.services.code.usage_sources import ensure_profile

    conn.execute(
        "INSERT INTO versions(id, library_id, version) VALUES(2, 1, '1.0-code')"
    )
    conn.execute(
        "INSERT INTO entity_source_bindings(doc_version_id, source_version_id)"
        " VALUES(1, 2)"
    )
    pid = ensure_profile(conn, version_id=2, name="implementation", source_ids=[])
    for members, support in (
        (["linkedplain", "numpy.linalg.norm"], 7),
        (["plainword", "numpy.linalg.norm"], 5),
    ):
        conn.execute(
            "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
            " pattern_hash, support, weighted_support, is_closed)"
            " VALUES(1, 2, ?, ?, ?, ?, ?, 1)",
            (pid, json.dumps(members), pattern_hash(members), support, float(support)),
        )
    for name in ("linkedplain", "plainword", "numpy.linalg.norm"):
        conn.execute(
            "INSERT INTO api_entities(version_id, library_id, qualified_name, kind)"
            " VALUES(2, 1, ?, 'function')",
            (name,),
        )
    for member in ("linkedplain", "numpy.linalg.norm"):
        conn.execute(
            "INSERT INTO api_clusters(library_id, version_id, profile_id, cluster_id,"
            " member, size, representative) VALUES(1, 2, ?, 1, ?, 2, 'linkedplain')",
            (pid, member),
        )
    conn.execute(
        "INSERT INTO doc_api_links(library_id, version_id, document_id, api_entity_id,"
        " match_kind, confidence) VALUES(1, 1, ?,"
        " (SELECT id FROM api_entities WHERE qualified_name='linkedplain' AND version_id=2),"
        " 'context_symbol', 0.6)",
        (ids["facet"],),
    )
    conn.commit()


def test_mining_reads_resolve_through_entity_source_binding(conn) -> None:
    """Bound source patterns answer under the document version key, with guards."""
    from libref.store.retriever.features import (
        _cluster_sets,
        _mined_api_names,
        _pattern_supports,
    )

    ids = _seed(conn)
    _seed_bound_source(conn, ids)
    names = _mined_api_names(conn, [1])
    assert "linkedplain" in names
    assert "numpy.linalg.norm" in names
    assert "plainword" not in names
    supports = _pattern_supports(conn, [1], wanted={"linkedplain"})
    assert supports[1] == [(["linkedplain", "numpy.linalg.norm"], 7)]
    assert {"linkedplain", "numpy.linalg.norm"} in _cluster_sets(conn, [1])[1]


def test_usage_api_names_cache_invalidates_on_mining_change(
    conn, tmp_path, monkeypatch
) -> None:
    """The shared vocabulary rebuilds when mined rows it was built from change."""
    ids = _seed(conn)
    _seed_bound_source(conn, ids)
    monkeypatch.chdir(tmp_path)
    settings = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=0.15)
    service = SearchService(conn, settings)
    first = service._usage_api_names([1])
    assert "linkedplain" in first
    assert service._usage_api_names([1]) == first
    from libref.services.code.usage_sources import ensure_profile

    pid = ensure_profile(conn, version_id=1, name="usage", source_ids=[])
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, weighted_support, is_closed)"
        " VALUES(1, 1, ?, ?, ?, 3, 3.0, 1)",
        (pid, json.dumps(["fresh.api"]), pattern_hash(["fresh.api"])),
    )
    conn.commit()
    assert "fresh.api" in service._usage_api_names([1])


def test_aligned_entities_join_coverage_evidence(conn, tmp_path, monkeypatch) -> None:
    """Confident alignment links supply entities the chunk metadata never carried."""
    from libref.store.retriever.candidates import _fetch_details

    ids = _seed(conn)
    conn.execute(
        "INSERT INTO api_entities(version_id, library_id, qualified_name, kind)"
        " VALUES(1, 1, 'aligned.only', 'function')"
    )
    conn.execute(
        "INSERT INTO doc_api_links(library_id, version_id, document_id, api_entity_id,"
        " match_kind, confidence) VALUES(1, 1, ?,"
        " (SELECT id FROM api_entities WHERE qualified_name='aligned.only'),"
        " 'context_symbol', 0.6)",
        (ids["plain"],),
    )
    conn.execute(
        "INSERT INTO api_entities(version_id, library_id, qualified_name, kind)"
        " VALUES(1, 1, 'fuzzy.only', 'function')"
    )
    conn.execute(
        "INSERT INTO doc_api_links(library_id, version_id, document_id, api_entity_id,"
        " match_kind, confidence) VALUES(1, 1, ?,"
        " (SELECT id FROM api_entities WHERE qualified_name='fuzzy.only'),"
        " 'name_fuzzy', 0.4)",
        (ids["plain"],),
    )
    conn.commit()
    details = _fetch_details(
        conn, [ids["plain"]], "quetzalhybrid", snippet_radius=40, snippet_cap=120
    )
    assert details[ids["plain"]]["entities"] == []
    assert details[ids["plain"]]["aligned_entities"] == ["aligned.only"]
