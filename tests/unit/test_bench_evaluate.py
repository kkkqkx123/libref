"""Judgment contract and pool diagnosis, the two pieces the waves build on.

Global scope lets a judgment ask which library answers, not which page; the
language pair decides which side of the cross-lingual comparison a row belongs
to; the pool buckets decide whether a different aggregation could have helped.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.bench.evaluate import (
    _block_in_pool,
    _check_gates,
    _classify_pool,
    _load,
    _vector_error_rate,
)

pytestmark = pytest.mark.unit


def _judgments_file(path, entries):
    target = path / "judgments.json"
    target.write_text(json.dumps(entries), encoding="utf-8")
    return target


def _entry(**overrides):
    base = {
        "id": "Q1",
        "type": "qualified",
        "query": "timeout settings",
        "targets": [],
    }
    base.update(overrides)
    return base


def test_load_derives_query_language_from_script(tmp_path):
    path = _judgments_file(
        tmp_path,
        {
            "corpus": [
                _entry(id="Q1", query="证书校验"),
                _entry(id="Q2", query="timeout settings"),
            ]
        },
    )
    data = _load(path)
    assert [entry["query_lang"] for entry in data["corpus"]] == ["zh", "en"]


def test_load_rejects_unknown_scope_and_language(tmp_path):
    path = _judgments_file(tmp_path, {"corpus": [_entry(scope="everywhere")]})
    with pytest.raises(SystemExit):
        _load(path)
    path = _judgments_file(tmp_path, {"corpus": [_entry(query_lang="fr")]})
    with pytest.raises(SystemExit):
        _load(path)


def test_vector_error_rate_counts_degraded_rows():
    payload = {
        "by_type": {
            "qualified": [{"vector_error": True}, {"vector_error": False}],
            "absent": [{"vector_error": True}],
        }
    }
    assert _vector_error_rate(payload) == pytest.approx(2 / 3)
    assert _vector_error_rate({"by_type": {}}) == 0.0


def test_check_gates_rejects_degraded_vector_lane():
    def payload(rate):
        return {
            "all": {"duplicate_rate": 0.0},
            "by_direction": {},
            "absent": {"abstain_rate": 0.5},
            "wrong_abstain": {"all": 0.0},
            "vector_error_rate": rate,
        }

    gates = {
        "invariants": {"max_duplicate_rate": 1.0, "max_wrong_abstain_rate": 1.0},
        "revisions": {"c/docs": "r1"},
        "precise_floors": {"c/docs": {}},
        "absent_abstain_floors": {"c/docs": 0.4},
        "real_floors": {},
        "cross_lingual_floors": {},
        "mining_floors": {},
    }
    degraded = _check_gates(
        {"c/docs": {"fused": payload(0.25)}},
        gates,
        real=True,
        revisions={"c/docs": "r1"},
    )
    assert any("vector_error_rate" in item for item in degraded)
    healthy = _check_gates(
        {"c/docs": {"fused": payload(0.0)}},
        gates,
        real=True,
        revisions={"c/docs": "r1"},
    )
    assert not any("vector_error_rate" in item for item in healthy)


def test_block_in_pool_requires_the_named_section():
    blocks = [
        (1, "https://d.example/a", "Guide / Install"),
        (2, "https://d.example/a", "Guide / Usage"),
    ]
    wanted = {"https://d.example/a"}
    assert _block_in_pool(blocks, wanted, "Usage") is True
    assert _block_in_pool(blocks, wanted, "Config") is False
    assert _block_in_pool(blocks, {"https://d.example/b"}, None) is False


def test_pool_buckets_separate_aggregation_from_recall():
    assert _classify_pool(2, True) == "kept"
    assert _classify_pool(0, True) == "aggregation_loss"
    assert _classify_pool(0, False) == "recall_loss"
