"""Parameter calibration locks: monotonicity, gating, and benchmark coverage.

Pure in-memory checks that pin the intended direction of each knob so later
calibration sweeps have a stable baseline. No database and no subprocess.
"""

from __future__ import annotations

import pytest

from libref.mining.cluster import cluster_apis, stability_report
from libref.mining.scoring import (
    capped_alpha,
    conditional_coverage_for_entities,
    query_api_anchors,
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


def test_capped_alpha_scales_with_reuse(monkeypatch, tmp_path) -> None:
    assert capped_alpha(0.0, 1.0) == 0.0
    assert capped_alpha(0.15, 0.0) == 0.0
    assert capped_alpha(0.15, 0.5) < capped_alpha(0.15, 2.0) < 0.15
    assert capped_alpha(0.15, 2.0) == pytest.approx(0.15 * (1 - 2.718281828**-2))


def test_query_api_anchors_require_mined_api_mentions(monkeypatch, tmp_path) -> None:
    names = ["a.x", "a.y", "b.z"]
    assert query_api_anchors("how to call a.x", names) == ["a.x"]
    assert query_api_anchors("use x with y", names) == ["a.x", "a.y"]
    assert query_api_anchors("conceptual overview", names) == []
    assert query_api_anchors("axiom of design", names) == []


def test_query_api_anchors_shared_tail_never_anchors(monkeypatch, tmp_path) -> None:
    names = ["a.x", "b.x", "c.y"]
    assert query_api_anchors("use x", names) == []
    assert query_api_anchors("use y", names) == ["c.y"]
    assert query_api_anchors("use b.x", names) == ["b.x"]
    assert query_api_anchors("use x and c.y", names) == ["c.y"]


def test_conditional_coverage_support_weighted_mean(monkeypatch, tmp_path) -> None:
    plist = [(["a.x", "a.y"], 10), (["a.x"], 1)]
    assert conditional_coverage_for_entities(["a.x"], ["a.x"], plist) == pytest.approx(
        (10 * 0.5 + 1 * 1.0) / 11
    )
    assert conditional_coverage_for_entities(
        {"a.x": 0.5, "a.y": 1.0}, ["a.x"], plist
    ) == pytest.approx((10 * 0.75 + 1 * 0.5) / 11)
    assert (
        conditional_coverage_for_entities([], ["a.x"], plist, clusters=[{"a.x", "a.y"}])
        == 0.0
    )


def test_conditional_coverage_requires_query_anchor(monkeypatch, tmp_path) -> None:
    plist = [(["a.x", "a.y"], 4), (["b.z"], 10)]
    assert conditional_coverage_for_entities(["b.z"], ["a.x"], plist) == 0.0
    assert conditional_coverage_for_entities(["a.x"], ["a.x"], plist) == pytest.approx(
        0.5
    )
    assert conditional_coverage_for_entities(
        ["a.x", "a.y"], ["a.x"], plist
    ) == pytest.approx(1.0)
    assert conditional_coverage_for_entities(["a.y"], ["a.y"], plist) == pytest.approx(
        0.5
    )
    assert conditional_coverage_for_entities([], ["a.x"], plist) == 0.0
    assert conditional_coverage_for_entities(
        ["a.x", "a.y"], ["a.x"], plist, clusters=[{"a.x", "a.y", "b.z"}]
    ) == pytest.approx(1.0)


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


def test_lift_metric_and_rare_rescue(monkeypatch, tmp_path) -> None:
    sets = [{"m.a"}] * 100 + [{"m.b", "m.c"}] * 5
    jaccard = cluster_apis(sets, threshold=0.15, min_size=2)
    lifted = cluster_apis(sets, threshold=2.0, min_size=2, metric="lift")
    assert len(jaccard) == 1
    assert lifted[0]["members"] == ["m.b", "m.c"]
    assert lifted[0]["rare_strong"] is False
    rescued = cluster_apis(
        sets,
        threshold=2.0,
        min_size=3,
        metric="lift",
        rescue_singletons=True,
        rescue_min_strength=2.0,
    )
    assert [row["members"] for row in rescued] == [["m.b", "m.c"]]
    assert rescued[0]["rare_strong"] is True
    report = stability_report(sets, threshold=2.0, metric="lift", samples=5)
    assert report[("m.b", "m.c")] == 1.0
    same = [{"x", "y"}] * 5
    assert [
        group["members"] for group in cluster_apis(same, threshold=0.15, min_size=2)
    ] == [
        group["members"]
        for group in cluster_apis(same, threshold=1.0, min_size=2, metric="lift")
    ]


def test_calibration_objective_weights_are_fixed(monkeypatch, tmp_path) -> None:
    from tests.e2e.bench.calibrate_thresholds import (
        OBJECTIVE_WEIGHTS,
        frontier,
        objective,
    )

    assert OBJECTIVE_WEIGHTS == {"ranking": 0.8, "coverage": 0.2}
    first = {"name": "a", "ranking": 0.8, "coverage": 0.2}
    second = {"name": "b", "ranking": 0.7, "coverage": 0.4}
    dominated = {"name": "c", "ranking": 0.6, "coverage": 0.1}
    assert objective(first) > objective(second)
    assert [row["name"] for row in frontier([dominated, first, second])] == [
        "a",
        "b",
    ]


def test_calibration_script_writes_frontier_and_variance(monkeypatch, tmp_path) -> None:
    import json

    from tests.e2e.bench.calibrate_thresholds import main

    grid = tmp_path / "grid.json"
    grid.write_text(
        json.dumps(
            {
                "judgment_version": "freeze-1",
                "variance_limit": 0.01,
                "candidates": [
                    {
                        "name": "stable",
                        "ranking": 0.8,
                        "coverage": 0.2,
                        "runs": [
                            {"ranking": 0.8, "coverage": 0.2},
                            {"ranking": 0.8, "coverage": 0.2},
                        ],
                    },
                    {
                        "name": "noisy",
                        "ranking": 0.9,
                        "coverage": 0.3,
                        "runs": [
                            {"ranking": 0.5, "coverage": 0.3},
                            {"ranking": 0.9, "coverage": 0.3},
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "report"
    monkeypatch.setattr(
        "sys.argv", ["calibrate_thresholds.py", str(grid), "--out", str(out)]
    )
    assert main() == 0
    report = json.loads((out / "calibration.json").read_text(encoding="utf-8"))
    assert report["frontier"] == ["stable"]
    assert report["rejected"] == ["noisy"]
    assert report["document_weight"] == 0.0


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
        "single_lane",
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
    assert settings.usage_coverage_alpha == 0
    assert settings.usage_expansion_budget == 0
    assert settings.usage_intent_filters is False
    assert settings.cluster_threshold >= 0
    assert settings.cluster_min_size >= 1
    assert settings.facet_topn >= 1
    assert settings.answer_weak_threshold <= settings.answer_strong_threshold
    assert settings.rerank_top_n <= settings.rerank_candidate_limit
