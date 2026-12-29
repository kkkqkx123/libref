"""Sweep variant table and annotation contract for the mining arms."""

from __future__ import annotations

import pytest

from tests.e2e.bench.sweep import (
    RETRIEVAL_VARIANTS,
    _annotate,
    _load_variants,
    _primary_metrics,
    _series,
)

pytestmark = pytest.mark.unit


def _mining(name: str) -> dict:
    return next(
        v
        for v in RETRIEVAL_VARIANTS
        if v["group"] == "mining_weight" and v["name"] == name
    )


def test_mining_matrix_covers_precise_limit_and_thorough_baselines() -> None:
    precise_off = _mining("off (precise)")
    assert precise_off["methods"] == ("precise",)
    assert _mining("filters_only (precise)")["overrides"] == {
        "usage_intent_filters": True
    }
    assert _mining("expansion10_limit20")["limit"] == 20
    assert _mining("off_limit20")["overrides"] == {}
    assert _mining("thorough_off")["methods"] == ("thorough",)
    assert _mining("expansion10")["methods"] == ("fused", "fused_rerank")
    # Every slice's off arm precedes its treatment arm in table order.
    names = [v["name"] for v in RETRIEVAL_VARIANTS if v["group"] == "mining_weight"]
    assert names.index("off (precise)") < names.index("filters_only (precise)")
    assert names.index("off_limit20") < names.index("expansion10_limit20")
    assert names.index("thorough_off") < names.index(
        "thorough_coverage0.15+expansion10"
    )
    assert names.index("off (default)") < names.index("expansion10")


def test_load_variants_defaults_limit_to_five(tmp_path) -> None:
    path = tmp_path / "variants.json"
    path.write_text('[{"group": "g", "name": "a", "overrides": {}}]', encoding="utf-8")
    variants = _load_variants(str(path))
    assert variants[0]["limit"] == 5


def test_primary_metrics_are_preregistered_per_group() -> None:
    assert _primary_metrics("mining_weight") == ("anchored_mrr", "expansion_recall")
    assert _primary_metrics("rrf") == ("mrr", "recall")


def _row(name: str, **extra):
    row = {
        "group": "mining_weight",
        "name": name,
        "corpus": "x/docs",
        "method": "fused",
        "limit": 5,
        "jitter": {},
    }
    row.update(extra)
    return row


def _series_map(rows, anchored_mrr_by_name):
    series = {}
    for row in rows:
        series[(row["group"], row["name"], row["corpus"], row["method"], 5)] = {
            "recall": [0.0] * 4,
            "mrr": [0.0] * 4,
            "ndcg": [0.0] * 4,
            "in_pool_block": [0.0] * 4,
            "in_pool20": [0.0] * 4,
            "anchored_mrr": anchored_mrr_by_name[row["name"]],
            "expansion_recall": [0.0] * 2,
            "filter_mrr": [],
            "filter_recall": [],
        }
    return series


def test_annotate_holm_and_jitter_gate_primary_significance() -> None:
    strong_rows = [
        _row("off (default)"),
        _row("strong"),
    ]
    _annotate(
        strong_rows,
        _series_map(
            strong_rows,
            {"off (default)": [0.0] * 4, "strong": [1.0] * 4},
        ),
    )
    assert strong_rows[1]["anchored_mrr_primary_significant"] is True
    assert strong_rows[1]["anchored_mrr_p_holm"] < 0.05

    noisy_rows = [
        _row("off (default)", jitter={"mrr_at_k": 0.5}),
        _row("noisy", jitter={"mrr_at_k": 0.5}),
    ]
    _annotate(
        noisy_rows,
        _series_map(
            noisy_rows,
            {"off (default)": [0.0] * 4, "noisy": [0.1] * 4},
        ),
    )
    assert noisy_rows[1]["delta_anchored_mrr_within_jitter"] is True
    assert noisy_rows[1]["anchored_mrr_primary_significant"] is False
    assert noisy_rows[1]["delta_anchored_mrr_mdd"] == pytest.approx(0.0)


def test_series_slices_only_eligible_rows() -> None:
    evaluation = {
        "by_type": {
            "qualified": [
                {
                    "gains": [2],
                    "best": 2,
                    "anchored": True,
                    "expansion_eligible": True,
                    "filter_triggered": True,
                    "in_pool_block": True,
                    "in_pool20_block": False,
                },
                {
                    "gains": [0],
                    "best": 1,
                    "anchored": False,
                    "expansion_eligible": False,
                    "filter_triggered": False,
                    "in_pool_block": False,
                    "in_pool20_block": False,
                },
            ],
            "absent": [{"gains": [], "best": 0, "anchored": True}],
        }
    }
    values = _series(evaluation, 5)
    assert values["anchored_mrr"] == [1.0]
    assert values["expansion_recall"] == [1.0]
    assert values["filter_mrr"] == [1.0]
    assert values["in_pool_block"] == [1.0, 0.0]
    assert "empty_rate" not in values
