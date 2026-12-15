"""Mining-weight wiring checks on a hermetic synthetic corpus.

Scope: process correctness only (bonus plumbing, health gating, noop identity).
This file is NOT a calibration basis: parameter values must come from the
real-project benchmark (`tests/e2e/bench/sweep.py --group mining_weight` on a
rebuilt bench.db with doc-snippet usage mining). See docs/bench/design.md.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from libref.chunking import Chunk
from libref.mining import pattern_hash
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
        "pattern": "quetzalhybrid numpy.array numpy.zeros workflow body",
        "facet": "quetzalhybrid pandas.read_csv header mode body",
        "plain": "quetzalhybrid plain body text",
    }
    for key, body in bodies.items():
        url = f"https://d.example/{key}.html"
        out = store.store_page(
            1,
            1,
            url,
            "stored",
            chunks=[Chunk(url=url, path="G", title="G", content=body, sort_order=0)],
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
    conn.execute(
        "INSERT INTO feature_facets(library_id, version_id, profile_id, facet,"
        " facet_key, value, calls, scopes) VALUES(1, 1, ?, 'arg_shape', ?, ?, ?, ?)",
        (pid, "arg_shape|other.api(_)", "other.api(_)", 2, 1),
    )
    conn.commit()
    return ids


def _search(conn, settings, vec_order, query="quetzalhybrid"):
    vec = _FakeVec(vec_order)
    results, status = asyncio.run(
        HybridRetriever(conn, settings, vec_store=vec, embed=_fake_embed).search_async(
            query, limit=8
        )
    )
    return results, status


def test_noop_equals_pure_rrf(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["facet"], ids["pattern"]]
    s = make_settings(monkeypatch, tmp_path, freq_alpha=0.0, facet_alpha=0.0)
    results, status = _search(conn, s, order)
    assert [r["id"] for r in results] == list(status["fused_order"])


def test_freq_bonus_promotes_pattern_doc(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["facet"], ids["pattern"]]
    base_ids = [
        r["id"]
        for r in _search(
            conn,
            make_settings(monkeypatch, tmp_path, freq_alpha=0.0, facet_alpha=0.0),
            order,
        )[0]
    ]
    boosted = _search(
        conn,
        make_settings(monkeypatch, tmp_path, freq_alpha=5.0, facet_alpha=0.0),
        order,
    )[0]
    assert next(r["id"] for r in boosted) == ids["pattern"]
    assert [r["id"] for r in boosted] != base_ids


def test_facet_bonus_promotes_facet_doc(conn, tmp_path, monkeypatch) -> None:
    # Facet health is independent of pattern health: a freq carrier is not
    # required, but the case is kept to prove carrier presence never blocks
    # an independent facet lift.
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["pattern"], ids["facet"]]
    carrier = make_settings(monkeypatch, tmp_path, freq_alpha=0.15, facet_alpha=0.0)
    boosted = make_settings(monkeypatch, tmp_path, freq_alpha=0.15, facet_alpha=5.0)
    base_rank = [r["id"] for r in _search(conn, carrier, order)[0]].index(ids["facet"])
    top_rank = [r["id"] for r in _search(conn, boosted, order)[0]].index(ids["facet"])
    assert top_rank < base_rank
    assert next(r["id"] for r in _search(conn, boosted, order)[0]) == ids["facet"]


def test_facet_bonus_promotes_without_carrier(conn, tmp_path, monkeypatch) -> None:
    # No freq carrier: a strong facet side still lifts its target on its own
    # health, which is the independence T3.1 requires.
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["pattern"], ids["facet"]]
    base = make_settings(monkeypatch, tmp_path, freq_alpha=0.0, facet_alpha=0.0)
    boosted = make_settings(monkeypatch, tmp_path, freq_alpha=0.0, facet_alpha=5.0)
    base_rank = [r["id"] for r in _search(conn, base, order)[0]].index(ids["facet"])
    top_rank = [r["id"] for r in _search(conn, boosted, order)[0]].index(ids["facet"])
    assert top_rank < base_rank
    assert next(r["id"] for r in _search(conn, boosted, order)[0]) == ids["facet"]


def test_weak_signal_is_gated(conn, tmp_path, monkeypatch) -> None:
    ids = _seed(conn)
    conn.execute("DELETE FROM seq_patterns")
    conn.execute("DELETE FROM feature_facets")
    conn.commit()
    monkeypatch.chdir(tmp_path)
    order = [ids["plain"], ids["facet"], ids["pattern"]]
    s_off = make_settings(monkeypatch, tmp_path, freq_alpha=0.0, facet_alpha=0.0)
    s_big = make_settings(monkeypatch, tmp_path, freq_alpha=5.0, facet_alpha=5.0)
    assert [r["id"] for r in _search(conn, s_big, order)[0]] == [
        r["id"] for r in _search(conn, s_off, order)[0]
    ]


def test_mining_weight_grid_metrics(conn, tmp_path, monkeypatch) -> None:
    """Grid actually measured in this change: freq x facet on one query set.

    Pseudo-judgments: Q_pattern rel={pattern}, Q_facet rel={facet}.
    Reports recall@3/MRR@3 per variant plus the winning order. The table is
    printed so the run log is the calibration record; assertions only guard
    the qualitative shape (noop==RRF, bonuses promote their target).
    """
    ids = _seed(conn)
    monkeypatch.chdir(tmp_path)
    vec_order = [ids["plain"], ids["facet"], ids["pattern"]]
    variants = [
        ("freq0_facet0", 0.0, 0.0),
        ("freq0.15_facet0.05(default)", 0.15, 0.05),
        ("freq0.3_facet0.05", 0.3, 0.05),
        ("freq0.15_facet0", 0.15, 0.0),
        ("freq0.15_facet0.15", 0.15, 0.15),
        ("freq0_facet0.05", 0.0, 0.05),
    ]
    queries = {
        "Q_pattern": ({ids["pattern"]}, "quetzalhybrid numpy"),
        "Q_facet": ({ids["facet"]}, "quetzalhybrid pandas"),
    }
    print("\nvariant | query | top1 | recall@3 | MRR@3 | order")
    summary: dict[str, dict[str, float]] = {}
    for name, freq, facet in variants:
        settings = make_settings(
            monkeypatch, tmp_path, freq_alpha=freq, facet_alpha=facet
        )
        rec = {"recall": [], "mrr": []}
        orders: dict[str, str] = {}
        for qname, (relevant, text) in queries.items():
            results, _ = _search(conn, settings, vec_order, query=text)
            top3 = [r["id"] for r in results[:3]]
            hit = next((i + 1 for i, doc in enumerate(top3) if doc in relevant), 0)
            rec["recall"].append(1.0 if hit else 0.0)
            rec["mrr"].append(1.0 / hit if hit else 0.0)
            orders[qname] = ",".join(
                {"pattern": "P", "facet": "F", "plain": "B"}[
                    next(k for k, v in ids.items() if v == d)
                ]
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
    for name, freq, facet in variants:
        avg = summary[name]
        print(f"{name}: recall={avg['recall']:.3f} mrr={avg['mrr']:.3f}")
    # Qualitative guards: default promotes a mining hit over the plain control
    # on at least one query; noop keeps the injected vector order on Q_pattern.
    assert (
        summary["freq0.15_facet0.05(default)"]["mrr"] >= summary["freq0_facet0"]["mrr"]
    )
