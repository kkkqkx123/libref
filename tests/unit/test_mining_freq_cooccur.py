"""Hand-checked golden samples for frequency, co-occurrence, and normalization."""

from __future__ import annotations

import pytest

from libref.mining.cooccur import cooccur_matrix, cooccur_strength
from libref.mining.frequency import exact_counts, level_counts, prune_to_top_n
from libref.mining.normalize import (
    build_table,
    decode_pattern,
    encode_sequences,
    reverse_table,
)


def test_level_counts_hand_computed(monkeypatch, tmp_path):
    names = ["a.b", "a.b", "a.c"]
    counts = level_counts(names)
    assert counts == {"a": 3, "a.b": 2, "a.c": 1}


def test_exact_counts_for_truncation(monkeypatch, tmp_path):
    names = ["a.b", "a.b", "a.c"]
    assert exact_counts(names) == {"a.b": 2, "a.c": 1}


def test_prune_to_top_n_per_depth(monkeypatch, tmp_path):
    counts = {"a": 10, "b": 5, "c": 1, "a.x": 7, "a.y": 2, "b.z": 9}
    kept = prune_to_top_n(counts, 1)
    assert kept == {"a": 10, "b.z": 9}


def test_cooccur_hand_computed(monkeypatch, tmp_path):
    sets = [{"a", "b", "c"}, {"a", "b"}, {"b", "c"}]
    matrix = cooccur_matrix(sets)
    assert matrix == {("a", "b"): 2, ("a", "c"): 1, ("b", "c"): 2}


def test_parse_rates_sum_to_one(monkeypatch, tmp_path):
    from libref.services.code.mining_read.health import (
        parse_rate_rows,
        probe_registry_diff,
    )

    rates = parse_rate_rows(
        [
            ("src", "ok", 6),
            ("src", "partial", 2),
            ("src", "unsupported", 1),
            ("src", "unlabeled", 1),
        ]
    )["src"]
    total = sum(
        rates[key]
        for key in ("parsed", "truncated", "mixed_unparseable", "placeholder")
    )
    assert total == pytest.approx(1.0)
    assert probe_registry_diff(["a"], ["a", "b"]) == {
        "missing": ["b"],
        "extra": [],
    }


def test_smoothed_strength_promotes_rare_tight_pair(monkeypatch, tmp_path):
    sets = [{"a"}] * 100 + [{"b", "c"}] * 5
    matrix = cooccur_matrix(sets)
    strength = cooccur_strength(sets)
    assert all(strength[key]["raw"] == matrix[key] for key in matrix)
    assert strength[("b", "c")]["lift"] > 1
    assert strength[("b", "c")]["pmi"] > 0


def test_normalize_roundtrip_sorted_ids(monkeypatch, tmp_path):
    names = ["numpy.zeros", "numpy.array", "numpy.array"]
    table = build_table(names)
    assert table == {"numpy.array": 0, "numpy.zeros": 1}
    encoded = encode_sequences([["numpy.array", "numpy.zeros"]], table)
    assert encoded == [[0, 1]]
    assert decode_pattern([0, 1], reverse_table(table)) == [
        "numpy.array",
        "numpy.zeros",
    ]
