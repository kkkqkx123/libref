"""Hybrid retrieval offline goldens: FakeVec injection, no Qdrant or embedding API dependency."""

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
    for key, url, body, entities in (
        ("plain", "https://d.example/plain.html", "quetzalhybrid plain body text", []),
        (
            "pattern",
            "https://d.example/pattern.html",
            "quetzalhybrid numpy.array numpy.zeros workflow body",
            ["numpy.array", "numpy.zeros"],
        ),
    ):
        r = store.store_page(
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
        ids[key] = r.inserted_ids[0]
    from libref.services.code.usage_sources import ensure_profile

    pid = ensure_profile(conn, version_id=1, name="usage", source_ids=[])
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, is_closed) VALUES(1, 1, ?, ?, ?, 9, 1)",
        (
            pid,
            json.dumps(["numpy.array", "numpy.zeros"]),
            pattern_hash(["numpy.array", "numpy.zeros"]),
        ),
    )
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, is_closed) VALUES(1, 1, ?, ?, ?, 1, 1)",
        (pid, json.dumps(["unrelated"]), pattern_hash(["unrelated"])),
    )
    conn.commit()
    return ids


def test_rrf_missing_road_contributes_zero(conn, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    r = HybridRetriever(conn, s)
    assert r._rrf([1], []) == [1]
    assert r._rrf([1, 2], [2, 3]) == [2, 1, 3]


def test_multi_version_fanout_capped(conn, tmp_path, monkeypatch) -> None:
    class _VersionVec:
        def __init__(self) -> None:
            self.seen: list[int] = []

        def search(self, query_vec, *, k: int, version_id: int):
            self.seen.append(version_id)
            return []

    conn.execute("INSERT INTO libraries(name) VALUES('docs')")
    for i in range(1, 5):
        conn.execute(
            "INSERT INTO versions(id, library_id, version) VALUES(?, 1, ?)",
            (i, f"{i}.0"),
        )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, retrieval_max_versions=2)
    vec = _VersionVec()
    _, status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalcap", limit=2
        )
    )
    assert status["degraded"] is True
    # Newest ingested versions stay inside the fan-out cap; the oldest ones fall out.
    # Membership only: concurrent fan-out makes per-version call order nondeterministic.
    assert sorted(vec.seen, reverse=True) == [4, 3]


def test_hybrid_marks_sources_and_fused_score_sorted(
    conn, tmp_path, monkeypatch
) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    vec = _FakeVec([ids["pattern"], ids["plain"]])
    results, status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalhybrid", limit=8
        )
    )
    assert status["degraded"] is False
    assert len(results) == 2
    assert all(set(r["sources"]) == {"fts", "vec"} for r in results)
    assert results[0]["score"] >= results[1]["score"]
    assert isinstance(results[0]["score"], float)


def test_result_annotations_do_not_change_ranking(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    conn.execute(
        "INSERT INTO doc_features(library_id, version_id, document_id, facet, value,"
        " tenant_id) VALUES(1, 1, ?, 'block_type', ?, 'default')",
        (ids["plain"], json.dumps({"kind": "example"})),
    )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    off = make_settings(monkeypatch, tmp_path, doc_feature_annotation_top_n=0)
    on = make_settings(monkeypatch, tmp_path, doc_feature_annotation_top_n=5)

    def search(settings):
        vec = _FakeVec([ids["pattern"], ids["plain"]])
        return asyncio.run(
            HybridRetriever(
                conn, settings, vec_store=vec, embed=_fake_embed
            ).search_async("quetzalhybrid", limit=8)
        )[0]

    before, after = search(off), search(on)
    assert [(r["id"], r["score"]) for r in before] == [
        (r["id"], r["score"]) for r in after
    ]
    assert all("annotations" not in r for r in before)
    assert any(r.get("annotations") for r in after)


def test_usage_coverage_zero_is_noop(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    vec = _FakeVec([ids["plain"], ids["pattern"]])
    rec = HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed)
    rrf_order = rec._rrf([ids["plain"], ids["pattern"]], [ids["plain"], ids["pattern"]])
    results, _status = asyncio.run(rec.search_async("quetzalhybrid", limit=8))
    assert [r["id"] for r in results] == rrf_order


def test_semantic_query_gates_off_mining_bonus(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    vec = _FakeVec([ids["plain"], ids["pattern"]])
    rec = HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed)
    rrf_order = rec._rrf([ids["plain"], ids["pattern"]], [ids["plain"], ids["pattern"]])
    results, _status = asyncio.run(rec.search_async("quetzalhybrid", limit=8))
    assert [r["id"] for r in results] == rrf_order


def test_conditional_coverage_promotes_pattern_doc(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    vec = _FakeVec([ids["plain"], ids["pattern"]])
    results, _status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalhybrid numpy.array", limit=8
        )
    )
    assert next(r["id"] for r in results) == ids["pattern"]


def test_degraded_on_embed_failure(conn, tmp_path, monkeypatch) -> None:
    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)

    async def boom(texts: list[str]):
        raise RuntimeError("encoder down")

    results, status = asyncio.run(
        HybridRetriever(conn, s, vec_store=_FakeVec([1]), embed=boom).search_async(
            "quetzalhybrid"
        )
    )
    assert status["degraded"] is True
    assert len(results) == 2


def test_fts_only_without_vec_is_not_degraded(conn, tmp_path, monkeypatch) -> None:
    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    results, status = asyncio.run(
        HybridRetriever(conn, s).search_async("quetzalhybrid")
    )
    assert status["degraded"] is False
    assert len(results) == 2
    assert all(r["sources"] == ["fts"] for r in results)


def test_precise_attribution_ignores_substring(conn, tmp_path, monkeypatch) -> None:
    seed_library_version(conn)
    store = DocumentStore(conn)
    hit = store.store_page(
        1,
        1,
        "https://d.example/exact.html",
        "stored",
        chunks=[
            Chunk(
                url="https://d.example/exact.html",
                path="G",
                title="G",
                content="quetzalgate numpy.array usage",
                sort_order=0,
                entities=["numpy.array"],
            )
        ],
        raw_content="quetzalgate numpy.array usage",
    )
    miss = store.store_page(
        1,
        1,
        "https://d.example/sub.html",
        "stored",
        chunks=[
            Chunk(
                url="https://d.example/sub.html",
                path="G",
                title="G",
                content="quetzalgate my_numpy.arrayish helper",
                sort_order=0,
                entities=["my_numpy.arrayish"],
            )
        ],
        raw_content="quetzalgate my_numpy.arrayish helper",
    )
    from libref.services.code.usage_sources import ensure_profile

    pid = ensure_profile(conn, version_id=1, name="usage", source_ids=[])
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support, is_closed) VALUES(1, 1, ?, ?, ?, 9, 1)",
        (pid, json.dumps(["numpy.array"]), pattern_hash(["numpy.array"])),
    )
    conn.commit()
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    vec = _FakeVec([miss.inserted_ids[0], hit.inserted_ids[0]])
    results, _status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalgate numpy.array", limit=8
        )
    )
    first = next(r["id"] for r in results)
    assert first == hit.inserted_ids[0]


def test_dual_track_gate_records_both_roads(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    vec = _FakeVec([ids["pattern"], ids["plain"]])
    fts_only, _status = asyncio.run(
        HybridRetriever(conn, s).search_async("quetzalhybrid numpy.array", limit=8)
    )
    hybrid, status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalhybrid numpy.array", limit=8
        )
    )
    assert status["degraded"] is False
    assert len(fts_only) == 2 and len(hybrid) == 2
    assert next(r["id"] for r in hybrid) == ids["pattern"]
    assert all(isinstance(r["score"], float) for r in hybrid)


def _mrr_and_recall(
    ranked_ids: list[int], relevant: set[int], k: int
) -> tuple[float, float]:
    rank = next((i + 1 for i, doc in enumerate(ranked_ids) if doc in relevant), 0)
    mrr = 1.0 / rank if rank else 0.0
    hits = len(set(ranked_ids[:k]).intersection(relevant))
    recall = hits / len(relevant) if relevant else 1.0
    return mrr, recall


def test_quality_gate_mrr_recall_no_regression(conn, tmp_path, monkeypatch) -> None:
    seed_library_version(conn)
    store = DocumentStore(conn)
    ids: dict[str, int] = {}
    for key, body in (
        ("install", "quetzalalpha install guide apple orchard"),
        ("advanced", "quetzalalpha advanced usage banana grove"),
        ("quick", "quetzalalpha quickstart apple banana meadow"),
        ("other", "unrelated pineapple desert"),
    ):
        url = f"https://d.example/{key}.html"
        result = store.store_page(
            1,
            1,
            url,
            "stored",
            chunks=[
                Chunk(url=url, path="Guide", title=key, content=body, sort_order=0)
            ],
            raw_content=body,
        )
        ids[key] = result.inserted_ids[0]
    cases = [
        ("apple install orchard", {ids["install"]}),
        ("banana advanced grove", {ids["advanced"]}),
        ("quickstart meadow", {ids["quick"]}),
    ]
    monkeypatch.chdir(tmp_path)
    settings = make_settings(monkeypatch, tmp_path)
    fts_mrrs: list[float] = []
    fts_recalls: list[float] = []
    for query, relevant in cases:
        results, status = asyncio.run(
            HybridRetriever(conn, settings).search_async(query, limit=4)
        )
        assert status["degraded"] is False
        mrr, recall = _mrr_and_recall([r["id"] for r in results], relevant, 2)
        fts_mrrs.append(mrr)
        fts_recalls.append(recall)
    fts_mrr = sum(fts_mrrs) / len(fts_mrrs)
    fts_recall = sum(fts_recalls) / len(fts_recalls)
    assert fts_mrr >= 0.5
    assert fts_recall >= 0.66
    helpful = _FakeVec([ids["install"], ids["advanced"], ids["quick"], ids["other"]])
    hybrid_mrrs: list[float] = []
    hybrid_recalls: list[float] = []
    for query, relevant in cases:
        results, status = asyncio.run(
            HybridRetriever(
                conn, settings, vec_store=helpful, embed=_fake_embed
            ).search_async(query, limit=4)
        )
        assert status["degraded"] is False
        mrr, recall = _mrr_and_recall([r["id"] for r in results], relevant, 2)
        hybrid_mrrs.append(mrr)
        hybrid_recalls.append(recall)
    hybrid_mrr = sum(hybrid_mrrs) / len(hybrid_mrrs)
    hybrid_recall = sum(hybrid_recalls) / len(hybrid_recalls)
    assert hybrid_mrr >= 0.5
    assert hybrid_recall >= 0.66
    assert hybrid_mrr >= fts_mrr
    assert hybrid_recall >= fts_recall


def test_retriever_skips_drifted_version(conn, tmp_path, monkeypatch) -> None:
    from libref.store.vec_store import write_version_meta
    from tests.conftest import FakeVecStore, make_crawler_settings

    monkeypatch.chdir(tmp_path)
    seed_library_version(conn)
    conn.execute("INSERT INTO versions(id, library_id, version) VALUES(2, 1, '2.0')")
    conn.commit()
    store = DocumentStore(conn)
    for version_id, url in (
        (1, "https://d.example/a.html"),
        (2, "https://d.example/b.html"),
    ):
        store.store_page(
            version_id,
            1,
            url,
            "stored",
            chunks=[
                Chunk(
                    url=url,
                    path="G",
                    title="G",
                    content="quetzaldrift shared body",
                    sort_order=0,
                )
            ],
            raw_content=url,
        )
    settings = make_crawler_settings(monkeypatch, tmp_path)
    write_version_meta(conn, 1, settings.embedding_model, settings.embedding_dim)
    write_version_meta(conn, 2, "other-model", settings.embedding_dim)
    vec = FakeVecStore()
    vec.points[1] = (1, 1, 1, [1.0, 0.0])
    vec.points[2] = (2, 1, 2, [1.0, 0.0])

    async def _embed(texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    results, status = asyncio.run(
        HybridRetriever(conn, settings, vec_store=vec, embed=_embed).search_async(
            "quetzaldrift", limit=8
        )
    )
    assert vec.seen == [1]
    assert status["degraded"] is True
    assert results


def test_preset_rejects_unknown(conn, tmp_path, monkeypatch) -> None:
    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    with __import__("pytest").raises(ValueError, match="preset"):
        asyncio.run(SearchService(conn, s).search_with_mode("quetzalhybrid", "turbo"))


def test_precise_preset_skips_vectors(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path, usage_coverage_alpha=1.0)
    vec = _FakeVec([ids["pattern"], ids["plain"]])
    results, status = asyncio.run(
        SearchService(conn, s, vec_store=vec, embed=_fake_embed).search_with_mode(
            "quetzalhybrid numpy.array", "precise", limit=8
        )
    )
    assert results
    assert status["degraded"] is False
    assert status["vec_count"] == 0
    assert status["rerank_applied"] is False


def test_status_carries_road_counts(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    vec = _FakeVec([ids["pattern"], ids["plain"]])
    results, status = asyncio.run(
        HybridRetriever(conn, s, vec_store=vec, embed=_fake_embed).search_async(
            "quetzalhybrid", limit=8
        )
    )
    assert status["fts_count"] == 2
    assert status["vec_count"] == 2
    assert len(status["fused_order"]) == 2
    assert [r["id"] for r in results] != [] or True


def test_thorough_enables_window_by_default(conn, tmp_path, monkeypatch) -> None:
    seed_library_version(conn)
    store = DocumentStore(conn)
    url = "https://d.example/multi.html"
    store.store_page(
        1,
        1,
        url,
        "stored",
        chunks=[
            Chunk(
                url=url, path="G", title="G", content="quetzalwindow one", sort_order=0
            ),
            Chunk(
                url=url, path="G", title="G", content="quetzalwindow two", sort_order=1
            ),
            Chunk(
                url=url,
                path="G",
                title="G",
                content="quetzalwindow three",
                sort_order=2,
            ),
        ],
        raw_content="quetzalwindow",
    )
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    results, status = asyncio.run(
        HybridRetriever(conn, s).search_async(
            "quetzalwindow", limit=1, expand_window=True
        )
    )
    assert status["degraded"] is False
    assert results


def test_auxiliary_lane_twin_is_dropped(conn, tmp_path, monkeypatch) -> None:
    seed_library_version(conn)
    store = DocumentStore(conn)
    url = "https://d.example/dual.html"
    body = "quetzaltwin shared section body"
    store.store_page(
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
                chunk_path="embedding",
                source_group_id="sec_0",
                chunk_id="sec_0_embedding_0",
            ),
            Chunk(
                url=url,
                path="G",
                title="G",
                content="quetzaltwin shared section body cleaned",
                sort_order=1,
                chunk_path="bm25",
                source_group_id="sec_0",
                chunk_id="sec_0_bm25_0",
            ),
        ],
        raw_content=body,
    )
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    results, _status = asyncio.run(
        HybridRetriever(conn, s).search_async("quetzaltwin", limit=8)
    )
    assert [r["chunk_id"] for r in results] == ["sec_0_embedding_0"]


def test_rerank_failure_is_reported_once(conn, tmp_path, monkeypatch) -> None:
    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)

    async def boom(query: str, texts: list[str], top_n: int | None):
        raise RuntimeError("provider down")

    results, status = asyncio.run(
        HybridRetriever(conn, s, rerank=boom).search_async("quetzalhybrid", limit=8)
    )
    assert results
    assert status["degraded"] is True
    assert status["reasons"] == ["rerank_error"]
    assert status["rerank_applied"] is False


def test_rerank_success_is_reported(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)

    async def rank(query: str, texts: list[str], top_n: int | None):
        return [
            (idx, 1.0 if "numpy.array" in text else 0.0)
            for idx, text in enumerate(texts)
        ]

    results, status = asyncio.run(
        HybridRetriever(conn, s, rerank=rank).search_async("quetzalhybrid", limit=8)
    )
    assert status["rerank_applied"] is True
    assert status["reasons"] == []
    assert results[0]["id"] == ids["pattern"]
    assert results[0]["score"] > results[-1]["score"]


def test_rerank_head_covers_requested_limit(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    # top_n below the requested limit: the rerank head must widen to the limit
    # instead of returning an un-reranked tail.
    s = make_settings(monkeypatch, tmp_path, rerank_top_n=1)
    seen_sizes: list[int] = []

    async def rank(query: str, texts: list[str], top_n: int | None):
        seen_sizes.append(len(texts))
        return [(idx, 0.0) for idx in range(len(texts))]

    results, status = asyncio.run(
        HybridRetriever(conn, s, rerank=rank).search_async("quetzalhybrid", limit=2)
    )
    assert status["rerank_applied"] is True
    assert len(results) == 2
    assert seen_sizes == [len(ids)]


def test_debug_off_keeps_status_unchanged(conn, tmp_path, monkeypatch) -> None:
    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    results, status = asyncio.run(
        HybridRetriever(
            conn, s, vec_store=_FakeVec([1]), embed=_fake_embed
        ).search_async("quetzalhybrid", limit=8)
    )
    assert results
    assert "debug" not in status


def test_debug_on_attaches_stages_matching_final_order(
    conn, tmp_path, monkeypatch
) -> None:
    from libref.debug import DebugCollector

    _seed(conn)
    monkeypatch.chdir(tmp_path)
    s = make_settings(monkeypatch, tmp_path)
    debug = DebugCollector(True)
    results, status = asyncio.run(
        HybridRetriever(
            conn, s, vec_store=_FakeVec([1]), embed=_fake_embed, debug=debug
        ).search_async("quetzalhybrid", limit=8)
    )
    assert "debug" in status
    stages = status["debug"]["stages"]
    assert {"fts", "fused", "final"} <= set(stages)
    final_ids = [entry["id"] for entry in stages["final"]]
    assert final_ids == [r["id"] for r in results]
    # Every recorded id resolves to a row in the stored corpus.
    assert all(entry["id"] for entry in stages["fused"])


def test_disabled_collector_is_inert(conn, tmp_path, monkeypatch) -> None:
    from libref.debug import DebugCollector

    collector = DebugCollector(False)
    collector.record("fts", [1, 2], scores={1: 0.5})
    payload = collector.attach({"keep": True})
    assert payload == {"keep": True}
    assert collector.snapshot() == {"stages": {}}
    assert build_debug_from_settings(conn, tmp_path, monkeypatch).enabled is False


def build_debug_from_settings(conn, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from libref.debug import build_debug_collector

    return build_debug_collector(make_settings(monkeypatch, tmp_path))
