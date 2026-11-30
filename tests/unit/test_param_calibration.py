"""Parameter calibration locks: monotonicity, gating, and benchmark coverage.

Pure in-memory checks that pin the intended direction of each knob so later
calibration sweeps have a stable baseline. No database and no subprocess.
"""

from __future__ import annotations

import pytest

from libref.mining.cluster import cluster_apis
from libref.mining.scoring import (
    capped_alpha,
    support_for_content,
    support_for_entities,
)
from libref.store.retriever.fusion import Fusion
from tests.conftest import make_settings

pytestmark = pytest.mark.unit


def _fusion(settings) -> Fusion:
    obj = Fusion.__new__(Fusion)
    obj._settings = settings
    return obj


def test_rrf_order_is_deterministic(monkeypatch, tmp_path) -> None:
    settings = make_settings(monkeypatch, tmp_path)
    fusion = _fusion(settings)
    first = fusion._rrf([1, 2, 3], [3, 2, 4])
    second = fusion._rrf([1, 2, 3], [3, 2, 4])
    assert first == second
    assert sorted(first) == [1, 2, 3, 4]


def test_rrf_larger_k_compresses_gaps_but_keeps_order(monkeypatch, tmp_path) -> None:
    narrow = _fusion(make_settings(monkeypatch, tmp_path, rrf_k=10))
    wide = _fusion(make_settings(monkeypatch, tmp_path, rrf_k=60))
    narrow_scores = narrow._rrf_scores([1, 2], [])
    wide_scores = wide._rrf_scores([1, 2], [])
    assert narrow._rrf([1, 2], []) == wide._rrf([1, 2], []) == [1, 2]
    narrow_gap = narrow_scores[1] - narrow_scores[2]
    wide_gap = wide_scores[1] - wide_scores[2]
    assert narrow_gap > wide_gap > 0


def test_rrf_vec_weight_promotes_vec_only_doc(monkeypatch, tmp_path) -> None:
    light = _fusion(make_settings(monkeypatch, tmp_path, rrf_w_vec=0.25))
    heavy = _fusion(make_settings(monkeypatch, tmp_path, rrf_w_vec=2.0))
    assert light._rrf([1], [2]) == [1, 2]
    assert heavy._rrf([1], [2]) == [2, 1]


def test_capped_alpha_gates_weak_reuse(monkeypatch, tmp_path) -> None:
    assert capped_alpha(0.0, 1.0) == 0.0
    assert capped_alpha(0.15, 0.0) == pytest.approx(0.02)
    assert capped_alpha(0.15, 2.0) == pytest.approx(0.15)


def test_support_normalization_is_monotone(monkeypatch, tmp_path) -> None:
    plist = [(["a.x", "a.y"], 4), (["a.x"], 2)]
    assert support_for_entities(["a.x"], plist) == pytest.approx(1.0)
    assert support_for_entities(["a.y"], plist) == pytest.approx(1.0)
    assert support_for_entities(["a.z"], plist) == 0.0
    assert support_for_entities([], plist) == 0.0
    assert support_for_content("call a.x then a.y", plist) == pytest.approx(1.0)
    assert support_for_content("unrelated text", plist) == 0.0


def test_cluster_threshold_is_monotone(monkeypatch, tmp_path) -> None:
    sets = [{"m.a", "m.b"}] * 4 + [{"m.a", "m.c"}] * 2
    loose = cluster_apis(sets, threshold=0.05, min_size=2)
    mid = cluster_apis(sets, threshold=0.15, min_size=2)
    tight = cluster_apis(sets, threshold=0.95, min_size=2)
    assert len(loose) >= len(mid) >= len(tight)
    assert len(loose) == 1
    seen: set[str] = set()
    for group in loose:
        seen.update(group.get("members", []))
    assert seen == {"m.a", "m.b", "m.c"}
    assert tight == []


def test_minsup_is_monotone_on_small_db(monkeypatch, tmp_path) -> None:
    from libref.mining import PrefixSpan

    db = [[0, 1], [0, 1], [0, 1], [0]]
    low = {(sup, tuple(p)) for sup, p in PrefixSpan(db).frequent(2)}
    high = {(sup, tuple(p)) for sup, p in PrefixSpan(db).frequent(4)}
    assert len(low) >= len(high)
    assert any(p == (0, 1) for _, p in low)
    assert all(p in {q for _, q in low} for _, p in high)


def test_sweep_covers_every_tunable_group(monkeypatch, tmp_path) -> None:
    from tests.e2e.bench.sweep import CHUNKING_VARIANTS, RETRIEVAL_VARIANTS

    retrieval_groups = {v["group"] for v in RETRIEVAL_VARIANTS}
    assert {
        "fts_weights",
        "rrf",
        "recall_budget",
        "assemble_window",
        "rerank_depth",
        "mining_weight",
    } <= retrieval_groups
    for group in retrieval_groups:
        names = [v["name"] for v in RETRIEVAL_VARIANTS if v["group"] == group]
        assert any("default" in name for name in names)
    chunking_groups = {v["group"] for v in CHUNKING_VARIANTS}
    assert {"chunk_bm25", "chunk_embed"} <= chunking_groups


def test_default_settings_hold_calibration_invariants(monkeypatch, tmp_path) -> None:
    settings = make_settings(monkeypatch, tmp_path)
    assert settings.rrf_k >= 1
    assert settings.candidate_multiplier >= 1
    assert settings.freq_alpha >= 0
    assert settings.facet_alpha >= 0
    assert settings.cluster_threshold >= 0
    assert settings.cluster_min_size >= 1
    assert settings.facet_topn >= 1
    assert settings.answer_weak_threshold <= settings.answer_strong_threshold
    assert settings.rerank_top_n <= settings.rerank_candidate_limit
