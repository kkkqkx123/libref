"""Parameter sweep over the real-project benchmark dataset.

Answers "how should the knobs be set" with measurements instead of intuition:
retrieval-time knobs are swept over the existing dataset, indexing-time knobs
(chunk budgets) rebuild their own dataset because chunking happens at build
time.

Usage:
    uv run python -m tests.e2e.bench.sweep [--out DIR] [--group NAME]... [--real]
        [--data DIR] [--manifest PATH] [--variants PATH]
        [--repeat N] [--diagnose]

Without `--real` the vector and rerank endpoints are the deterministic stand-ins;
with it they are the real models from the repository environment file, which is
what makes the fusion and rerank knobs calibrated rather than merely wired.

`--variants` replaces the retrieval variant table for threshold grids and sub-arms,
`--repeat N` measures run-to-run jitter, and `--diagnose` records query anchor
coverage per corpus and query type. Every run reads the whole judgment set:
the arms are pre-registered comparisons, not fits, so no half is held out.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUTPUT = HERE / "outputs" / "retrieval-bench"

# name -> settings overrides; the first entry of each group is the shipped default.
RETRIEVAL_VARIANTS: list[dict[str, Any]] = [
    {
        "group": "fts_weights",
        "name": "title5_path3 (default)",
        "overrides": {},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "fts_weights",
        "name": "title10_path3",
        "overrides": {"fts_w_title": 10.0},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "fts_weights",
        "name": "title1_path3",
        "overrides": {"fts_w_title": 1.0},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "fts_weights",
        "name": "title5_path1",
        "overrides": {"fts_w_path": 1.0},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "fts_weights",
        "name": "title5_path8",
        "overrides": {"fts_w_path": 8.0},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "rrf",
        "name": "k20_vec1.0 (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "rrf",
        "name": "k10_vec1.0",
        "overrides": {"rrf_k": 10},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "rrf",
        "name": "k60_vec1.0",
        "overrides": {"rrf_k": 60},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "rrf",
        "name": "k20_vec0.5",
        "overrides": {"rrf_w_vec": 0.5},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "rrf",
        "name": "k20_vec0.25",
        "overrides": {"rrf_w_vec": 0.25},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "rrf",
        "name": "k20_vec1.5",
        "overrides": {"rrf_w_vec": 1.5},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "recall_budget",
        "name": "mult3_floor30 (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "recall_budget",
        "name": "mult1_floor10",
        "overrides": {"candidate_multiplier": 1, "rerank_candidate_limit": 10},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "recall_budget",
        "name": "mult6_floor60",
        "overrides": {"candidate_multiplier": 6, "rerank_candidate_limit": 60},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "assemble_window",
        "name": "mult2_min10 (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "assemble_window",
        "name": "mult1_min5",
        "overrides": {"assemble_multiplier": 1, "assemble_min": 5},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "assemble_window",
        "name": "mult4_min20",
        "overrides": {"assemble_multiplier": 4, "assemble_min": 20},
        "kinds": ("docs", "code"),
        "methods": ("fused",),
    },
    {
        "group": "rerank_depth",
        "name": "top_n10 (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused_rerank",),
    },
    {
        "group": "rerank_depth",
        "name": "top_n5",
        "overrides": {"rerank_top_n": 5},
        "kinds": ("docs", "code"),
        "methods": ("fused_rerank",),
    },
    {
        "group": "rerank_depth",
        "name": "top_n30",
        "overrides": {"rerank_top_n": 30},
        "kinds": ("docs", "code"),
        "methods": ("fused_rerank",),
    },
    {
        "group": "mining_weight",
        "name": "off (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "conditional_coverage0.15",
        "overrides": {"usage_coverage_alpha": 0.15},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "conditional_coverage0.15+expansion+filters",
        "overrides": {
            "usage_coverage_alpha": 0.15,
            "usage_expansion_budget": 10,
            "usage_intent_filters": True,
        },
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "expansion10",
        "overrides": {"usage_expansion_budget": 10},
        "kinds": ("docs",),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "filters_only",
        "overrides": {"usage_intent_filters": True},
        "kinds": ("docs",),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "coverage0.15+expansion10",
        "overrides": {
            "usage_coverage_alpha": 0.15,
            "usage_expansion_budget": 10,
        },
        "kinds": ("docs",),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "mining_weight",
        "name": "off (precise)",
        "overrides": {},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "mining_weight",
        "name": "filters_only (precise)",
        "overrides": {"usage_intent_filters": True},
        "kinds": ("docs",),
        "methods": ("precise",),
    },
    {
        "group": "mining_weight",
        "name": "off_limit20",
        "overrides": {},
        "kinds": ("docs",),
        "methods": ("fused",),
        "limit": 20,
    },
    {
        "group": "mining_weight",
        "name": "expansion10_limit20",
        "overrides": {"usage_expansion_budget": 10},
        "kinds": ("docs",),
        "methods": ("fused",),
        "limit": 20,
    },
    {
        "group": "mining_weight",
        "name": "thorough_off",
        "overrides": {},
        "kinds": ("docs",),
        "methods": ("thorough",),
    },
    {
        "group": "mining_weight",
        "name": "thorough_coverage0.15+expansion10",
        "overrides": {
            "usage_coverage_alpha": 0.15,
            "usage_expansion_budget": 10,
        },
        "kinds": ("docs",),
        "methods": ("thorough",),
    },
    {
        "group": "single_lane",
        "name": "fused (default)",
        "overrides": {},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "single_lane",
        "name": "fts_only (rrf_w_vec=0)",
        "overrides": {"rrf_w_vec": 0.0},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
    {
        "group": "single_lane",
        "name": "vec_only (rrf_w_fts=0)",
        "overrides": {"rrf_w_fts": 0.0},
        "kinds": ("docs", "code"),
        "methods": ("fused", "fused_rerank"),
    },
]

# Indexing-time variants: each rebuilds its own data set, docs corpus only.
CHUNKING_VARIANTS: list[dict[str, Any]] = [
    {"group": "chunk_bm25", "name": "150_45 (default)", "overrides": {}},
    {
        "group": "chunk_bm25",
        "name": "80_30",
        "overrides": {"chunk_bm25_max_terms": 80, "chunk_bm25_min_terms": 30},
    },
    {
        "group": "chunk_bm25",
        "name": "300_90",
        "overrides": {"chunk_bm25_max_terms": 300, "chunk_bm25_min_terms": 90},
    },
    {
        "group": "chunk_embed",
        "name": "512_150 (default)",
        "overrides": {},
    },
    {
        "group": "chunk_embed",
        "name": "320_96",
        "overrides": {
            "chunk_embed_max_tokens": 320,
            "chunk_embed_min_tokens": 96,
            "chunk_embed_overlap_tokens": 32,
        },
    },
    {
        "group": "chunk_embed",
        "name": "256_80",
        "overrides": {
            "chunk_embed_max_tokens": 256,
            "chunk_embed_min_tokens": 80,
            "chunk_embed_overlap_tokens": 32,
        },
    },
]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="sweep retrieval parameters")
    parser.add_argument("--out", default=str(OUTPUT))
    parser.add_argument("--data", default=str(DATA))
    parser.add_argument(
        "--group", action="append", default=None, help="restrict to one or more groups"
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="use the real embedding and rerank models from the environment file",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="frozen fixture manifest path (defaults to DATA/manifest.json)",
    )
    parser.add_argument(
        "--variants",
        default=None,
        help="JSON file replacing the retrieval variant table for grid sweeps",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="repeat each variant this many times to measure run-to-run jitter",
    )
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="write query anchor coverage and corpus mining health to diagnostics.json",
    )
    parser.add_argument(
        "--vector-cache",
        default=None,
        help="optional local pickle cache for prepared real embeddings",
    )
    return parser.parse_args()


def _load_variants(path: str | None) -> list[dict[str, Any]]:
    """Load an explicit variant table; each entry must carry group/name/overrides."""
    if path is None:
        return RETRIEVAL_VARIANTS
    variants = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(variants, dict):
        variants = variants.get("retrieval", [])
    if not isinstance(variants, list) or not variants:
        raise SystemExit(f"variant file holds no retrieval variants: {path}")
    for variant in variants:
        for key in ("group", "name", "overrides"):
            if key not in variant:
                raise SystemExit(f"variant missing {key}: {variant}")
        variant.setdefault("kinds", ("docs", "code"))
        variant.setdefault("methods", ("fused", "fused_rerank"))
        variant.setdefault("limit", 5)
    return variants


def _fixture_ids(fixtures: dict[str, Any], kinds: tuple[str, ...]) -> list[str]:
    """Fixture ids of the requested kinds, in manifest order."""
    return [name for name, info in fixtures.items() if info["kind"] in kinds]


def _run_retrieval_variants(
    data_dir: Path,
    manifest_path: Path,
    groups: set[str] | None,
    real: bool,
    repeat: int,
    variants: list[dict[str, Any]],
    vector_cache: Path | None = None,
) -> list[dict[str, Any]]:
    from libref.db import open_db
    from tests.e2e.bench.evaluate import (
        _aggregate,
        _evaluate_corpus,
        _load,
        _url_for,
    )
    from tests.e2e.bench.fakes import (
        BagOfTermsEmbedder,
        SqliteVecStore,
        bench_settings,
        real_embedder,
        real_rerank,
        real_settings,
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    judgments = _load()
    fixtures = manifest["fixtures"]
    scopes = {
        name: {
            "library": info["library"],
            "version": info["version"],
            "ecosystem": info["ecosystem"],
        }
        for name, info in fixtures.items()
    }
    urls = {name: _url_for(info) for name, info in fixtures.items()}
    conn = open_db(data_dir / "bench.db")
    base_settings = (
        real_settings(data_dir / "bench.db")
        if real
        else bench_settings(data_dir / "bench.db")
    )
    if real:
        embedder = real_embedder(base_settings)
        rerank = real_rerank(base_settings)
    else:
        embedder = BagOfTermsEmbedder()
        rerank = None
    vectors = SqliteVecStore(conn, embedder, vector_cache)
    asyncio.run(vectors.prepare())
    rows: list[dict[str, Any]] = []
    series: dict[tuple[str, str, str, str, int], dict[str, list[float]]] = {}
    try:
        for variant in variants:
            if groups and variant["group"] not in groups:
                continue
            model = real_settings if real else bench_settings
            settings = model(data_dir / "bench.db", **variant["overrides"])
            started = time.monotonic()
            limit_k = int(variant.get("limit", 5))
            for corpus in _fixture_ids(fixtures, variant["kinds"]):
                if corpus not in judgments:
                    continue
                repeats: list[dict[str, Any]] = []
                for _ in range(max(1, repeat)):
                    repeats.append(
                        asyncio.run(
                            _evaluate_corpus(
                                conn,
                                settings,
                                judgments[corpus],
                                urls[corpus],
                                scopes[corpus],
                                limit_k,
                                embedder=embedder,
                                vectors=vectors,
                                rerank=rerank,
                                methods=tuple(variant["methods"]),
                            )
                        )
                    )
                summary = _aggregate(repeats[-1], limit_k)
                for method in variant["methods"]:
                    metrics = summary[method]["all"]
                    series[
                        (variant["group"], variant["name"], corpus, method, limit_k)
                    ] = _series(repeats[-1][method], limit_k)
                    by_type = {
                        name: {
                            "queries": item["queries"],
                            "recall_at_k": item["recall_at_k"],
                            "mrr_at_k": item["mrr_at_k"],
                            "empty_rate": item["empty_rate"],
                        }
                        for name, item in summary[method]["by_type"].items()
                    }
                    jitter = _jitter(repeats, method, limit_k)
                    rows.append(
                        {
                            "group": variant["group"],
                            "name": variant["name"],
                            "corpus": corpus,
                            "method": method,
                            "limit": limit_k,
                            "recall_at_k": metrics["recall_at_k"],
                            "mrr_at_k": metrics["mrr_at_k"],
                            "ndcg_at_k": metrics["ndcg_at_k"],
                            "empty_rate": metrics["empty_rate"],
                            "in_pool": _pool_rate(repeats[-1][method], "in_pool"),
                            "in_pool_block": _pool_rate(
                                repeats[-1][method], "in_pool_block"
                            ),
                            "in_pool20": _pool_rate(
                                repeats[-1][method], "in_pool20_block"
                            ),
                            "anchored_queries": _subset_count(
                                repeats[-1][method], "anchored"
                            ),
                            "expansion_queries": _subset_count(
                                repeats[-1][method], "expansion_eligible"
                            ),
                            "filter_queries": _subset_count(
                                repeats[-1][method], "filter_triggered"
                            ),
                            "intent_queries": _subset_count(
                                repeats[-1][method], "intent_query"
                            ),
                            "median_ms": metrics.get("median_ms", 0.0),
                            "duplicate_rate": metrics["duplicate_rate"],
                            "by_type": by_type,
                            "jitter": jitter,
                        }
                    )
            elapsed = int((time.monotonic() - started) * 1000)
            for row in rows:
                if row["group"] == variant["group"] and row["name"] == variant["name"]:
                    row["elapsed_ms"] = elapsed
    finally:
        conn.close()
    _annotate(rows, series)
    return rows


def _run_chunking_variants(groups: set[str] | None, real: bool) -> list[dict[str, Any]]:
    from libref.db import open_db
    from tests.e2e.bench import archive as bench_archive
    from tests.e2e.bench.build import build
    from tests.e2e.bench.evaluate import _aggregate, _evaluate_corpus, _load, _url_for
    from tests.e2e.bench.fakes import (
        BagOfTermsEmbedder,
        bench_settings,
        real_embedder,
        real_rerank,
        real_settings,
    )

    judgments = _load()
    docs_ids = [
        bench_archive.fixture_id(entry)
        for entry in bench_archive.select()
        if entry["kind"] == "docs"
    ]
    if not docs_ids:
        raise SystemExit("spec holds no documents fixture to sweep chunk budgets on")
    # Indexing knobs rebuild the dataset, so they are swept on the first
    # documents fixture in spec order rather than on every project.
    docs_id = docs_ids[0]
    rows: list[dict[str, Any]] = []
    series: dict[tuple[str, str, str, str, int], dict[str, list[float]]] = {}
    for variant in CHUNKING_VARIANTS:
        if groups and variant["group"] not in groups:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "data"
            started = time.monotonic()
            manifest = build(
                out_dir,
                names=[docs_id],
                settings_overrides=variant["overrides"],
            )
            corpus = manifest["fixtures"][docs_id]
            scope = {
                "library": corpus["library"],
                "version": corpus["version"],
                "ecosystem": corpus["ecosystem"],
            }
            model = real_settings if real else bench_settings
            settings = model(out_dir / "bench.db", **variant["overrides"])
            if real:
                embedder = real_embedder(settings)
                rerank = real_rerank(settings)
            else:
                embedder = BagOfTermsEmbedder()
                rerank = None
            conn = open_db(out_dir / "bench.db")
            try:
                evaluation = asyncio.run(
                    _evaluate_corpus(
                        conn,
                        settings,
                        judgments[docs_id],
                        _url_for(corpus),
                        scope,
                        5,
                        embedder=embedder,
                        rerank=rerank,
                        methods=("precise", "fused"),
                    )
                )
                summary = _aggregate(evaluation, 5)
                for method in ("precise", "fused"):
                    metrics = summary[method]["all"]
                    series[(variant["group"], variant["name"], docs_id, method, 5)] = (
                        _series(evaluation[method], 5)
                    )
                    rows.append(
                        {
                            "group": variant["group"],
                            "name": variant["name"],
                            "corpus": docs_id,
                            "method": method,
                            "recall_at_k": metrics["recall_at_k"],
                            "mrr_at_k": metrics["mrr_at_k"],
                            "ndcg_at_k": metrics["ndcg_at_k"],
                            "limit": 5,
                            "median_ms": metrics.get("median_ms", 0.0),
                            "duplicate_rate": metrics["duplicate_rate"],
                            "chunks": corpus["chunks"],
                            "pages": corpus["pages"],
                            "elapsed_ms": int((time.monotonic() - started) * 1000),
                        }
                    )
            finally:
                conn.close()
    _annotate(rows, series)
    return rows


def _answerable_rows(evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        row
        for name, group in evaluation["by_type"].items()
        if name != "absent"
        for row in group
    ]


def _pool_rate(evaluation: dict[str, Any], field: str) -> float:
    """Share of answerable queries whose target block appears in the pool."""
    rows = _answerable_rows(evaluation)
    return sum(1.0 for row in rows if row.get(field)) / max(1, len(rows))


def _subset_count(evaluation: dict[str, Any], field: str) -> int:
    """Eligible answerable queries for one canonical mining slice."""
    return sum(1 for row in _answerable_rows(evaluation) if row.get(field))


def _jitter(repeats: list[dict[str, Any]], method: str, k: int = 5) -> dict[str, float]:
    """Max-min spread across repeats of one variant; zero for a single run."""
    if len(repeats) < 2:
        return {}
    keys = ("recall_at_k", "mrr_at_k", "ndcg_at_k", "empty_rate")
    out: dict[str, float] = {}
    for key in keys:
        values = []
        for evaluation in repeats:
            rows = _answerable_rows(evaluation[method])
            if key == "empty_rate":
                values.append(
                    sum(1.0 for row in rows if row.get("count", 0) == 0)
                    / max(1, len(rows))
                )
            else:
                from tests.e2e.bench.metrics import per_query

                values.append(
                    sum(per_query(row, k)[key.removesuffix("_at_k")] for row in rows)
                    / max(1, len(rows))
                )
        out[key] = max(values) - min(values)
    return out


def _series(evaluation: dict[str, Any], k: int) -> dict[str, list[float]]:
    """Aligned per-query series: ranking metrics plus canonical mining slices.

    Slice series keep only eligible queries; eligibility is variant-independent,
    so the sliced baseline and variant lists stay paired index for index.
    Structural rates (empty results) are reported as absolutes in the row, not
    as effects, so they never enter these series.
    """
    from tests.e2e.bench.metrics import metric_series

    rows = _answerable_rows(evaluation)
    values = metric_series(rows, k)
    values["in_pool_block"] = [1.0 if row.get("in_pool_block") else 0.0 for row in rows]
    values["in_pool20"] = [1.0 if row.get("in_pool20_block") else 0.0 for row in rows]
    values["anchored_mrr"] = [
        value
        for row, value in zip(rows, values["mrr"], strict=True)
        if row.get("anchored")
    ]
    values["expansion_recall"] = [
        value
        for row, value in zip(rows, values["recall"], strict=True)
        if row.get("expansion_eligible")
    ]
    values["filter_mrr"] = [
        value
        for row, value in zip(rows, values["mrr"], strict=True)
        if row.get("filter_triggered")
    ]
    values["filter_recall"] = [
        value
        for row, value in zip(rows, values["recall"], strict=True)
        if row.get("filter_triggered")
    ]
    values["intent_mrr"] = [
        value
        for row, value in zip(rows, values["mrr"], strict=True)
        if row.get("intent_query")
    ]
    return values


EFFECT_METRICS = (
    "recall",
    "mrr",
    "ndcg",
    "in_pool_block",
    "in_pool20",
    "anchored_mrr",
    "expansion_recall",
    "filter_mrr",
    "filter_recall",
    "intent_mrr",
)

_JITTER_KEY = {
    "recall": "recall_at_k",
    "mrr": "mrr_at_k",
    "anchored_mrr": "mrr_at_k",
    "filter_mrr": "mrr_at_k",
    "expansion_recall": "recall_at_k",
    "filter_recall": "recall_at_k",
    "intent_mrr": "mrr_at_k",
    "ndcg": "ndcg_at_k",
}


def _primary_metrics(group: str) -> tuple[str, ...]:
    """Pre-registered decision metrics; every other metric is auxiliary evidence."""
    if group == "mining_weight":
        return ("anchored_mrr", "expansion_recall")
    return ("mrr", "recall")


def _annotate(
    rows: list[dict[str, Any]],
    series: dict[tuple[str, str, str, str, int], dict[str, list[float]]],
) -> None:
    """Attach paired differences against the shipped default of each slice.

    The baseline is the first variant of its (group, limit, corpus, method)
    slice, so a limit-20 or precise arm pairs against its own off arm rather
    than against a different-k ranking. Each difference carries its bootstrap
    interval, its minimum detectable difference, a resampling p-value, and a
    total interval that folds the repeat jitter of both arms into the query
    sampling variance. Primary metrics additionally pass a Holm correction
    across the slice family before they may be reported significant.
    """
    import math

    from tests.e2e.bench.metrics import holm_adjust, paired_delta

    baseline: dict[tuple[str, int, str, str], str] = {}
    jitter_by_key: dict[tuple[str, str, str, str, int], dict[str, float]] = {}
    for row in rows:
        slice_key = (
            row["group"],
            int(row.get("limit", 5)),
            row["corpus"],
            row["method"],
        )
        baseline.setdefault(slice_key, row["name"])
        jitter_by_key[
            (
                row["group"],
                row["name"],
                row["corpus"],
                row["method"],
                int(row.get("limit", 5)),
            )
        ] = row.get("jitter") or {}
    for row in rows:
        limit_k = int(row.get("limit", 5))
        base_name = baseline[(row["group"], limit_k, row["corpus"], row["method"])]
        key = (row["group"], row["name"], row["corpus"], row["method"], limit_k)
        base_key = (row["group"], base_name, row["corpus"], row["method"], limit_k)
        if key not in series or base_key not in series:
            continue
        base_jitter = jitter_by_key.get(base_key, {})
        own_jitter = jitter_by_key.get(key, {})
        for metric in EFFECT_METRICS:
            if metric not in series[key] or metric not in series[base_key]:
                continue
            delta = paired_delta(series[key][metric], series[base_key][metric])
            row[f"delta_{metric}"] = delta["delta"]
            row[f"delta_{metric}_lo"] = delta["lo"]
            row[f"delta_{metric}_hi"] = delta["hi"]
            row[f"delta_{metric}_mdd"] = delta["mdd"]
            row[f"{metric}_p_value"] = delta["p_value"]
            row[f"{metric}_significant"] = delta["significant"]
            jitter_key = _JITTER_KEY.get(metric)
            band = 0.0
            sd_total = 0.0
            if jitter_key:
                # A three-run range estimates a normal sigma at range / 1.693.
                own_sd = float(own_jitter.get(jitter_key, 0.0)) / 1.693
                base_sd = float(base_jitter.get(jitter_key, 0.0)) / 1.693
                band = max(
                    float(own_jitter.get(jitter_key, 0.0)),
                    float(base_jitter.get(jitter_key, 0.0)),
                )
                boot_se = (
                    (delta["hi"] - delta["lo"]) / (2 * 1.96)
                    if delta["hi"] > delta["lo"]
                    else 0.0
                )
                sd_total = math.sqrt(boot_se**2 + own_sd**2 + base_sd**2)
            half = 1.96 * sd_total
            row[f"delta_{metric}_lo_total"] = delta["delta"] - half
            row[f"delta_{metric}_hi_total"] = delta["delta"] + half
            row[f"{metric}_significant_total"] = (
                bool(
                    sd_total
                    and (
                        row[f"delta_{metric}_lo_total"] > 0
                        or row[f"delta_{metric}_hi_total"] < 0
                    )
                )
                if band
                else delta["significant"]
            )
            row[f"delta_{metric}_within_jitter"] = bool(
                band and abs(delta["delta"]) <= band
            )
    # Holm step-down over each slice family (variants x primary metrics).
    families: dict[tuple[str, int, str, str], list[tuple[dict[str, Any], str]]] = {}
    for row in rows:
        slice_key = (
            row["group"],
            int(row.get("limit", 5)),
            row["corpus"],
            row["method"],
        )
        if row["name"] == baseline[slice_key]:
            continue
        for metric in _primary_metrics(row["group"]):
            if f"{metric}_p_value" in row:
                families.setdefault(slice_key, []).append((row, metric))
    for entries in families.values():
        adjusted = holm_adjust([row[f"{metric}_p_value"] for row, metric in entries])
        for (row, metric), adj in zip(entries, adjusted, strict=True):
            row[f"{metric}_p_holm"] = adj
            row[f"{metric}_primary_significant"] = bool(
                adj < 0.05 and row.get(f"{metric}_significant_total")
            )
    for row in rows:
        for metric in EFFECT_METRICS:
            row.setdefault(f"{metric}_p_holm", row.get(f"{metric}_p_value", 1.0))
            row.setdefault(f"{metric}_primary_significant", False)


def _delta_cell(item: dict[str, Any], metric: str) -> str:
    primary = metric in _primary_metrics(str(item.get("group", "")))
    marked = (
        bool(item.get(metric + "_primary_significant"))
        if primary
        else bool(item.get(metric + "_significant"))
    )
    noise = "·噪声内" if item.get(f"delta_{metric}_within_jitter") else ""
    return (
        f"{item.get('delta_' + metric, 0.0):+.3f} "
        f"[{item.get('delta_' + metric + '_lo', 0.0):+.3f}, "
        f"{item.get('delta_' + metric + '_hi', 0.0):+.3f}] "
        f"| {'是' if marked else '否'}{noise} |"
    )


def _write(out_dir: Path, rows: list[dict[str, Any]]) -> Path:
    lines = ["# 参数扫描结果", ""]
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(row["group"], []).append(row)
    for group, items in groups.items():
        lines.append(f"## {group}")
        lines.append("")
        has_chunks = any("chunks" in item for item in items)
        has_jitter = any(item.get("jitter") for item in items)
        lines.append(
            "主指标显著性已经 Holm 校正并计入重复抖动；空结果率与重复率 "
            "仅作结构不变量绝对值，不作效应比较。标注“噪声内”表示效应未超出重复抖动带。"
        )
        lines.append("")
        columns = [
            "变体",
            "语料",
            "方法",
            "limit",
            "recall@k",
            "MRR@k",
            "nDCG@k",
            "空结果率",
            "池命中块",
            "池20块",
            "重复率",
            "延迟中位ms",
            "Δrecall [95%] | 显著",
            "ΔMRR [95%] | 显著",
            "ΔnDCG [95%] | 显著",
            "Δ池命中块 [95%] | 显著",
            "Δ锚定MRR [95%] | 主显著",
            "Δ扩张Recall [95%] | 主显著",
            "Δ过滤MRR [95%] | 显著",
            "Δ意图MRR [95%] | 显著",
        ]
        if has_chunks:
            columns.append("块数")
        if has_jitter:
            columns.append("三次抖动")
        lines.append("| " + " | ".join(columns) + " |")
        lines.append("|" + "---|" * len(columns))
        for item in items:
            cells = [
                str(item["name"]),
                str(item["corpus"]),
                str(item["method"]),
                str(item.get("limit", 5)),
                f"{item['recall_at_k']:.3f}",
                f"{item['mrr_at_k']:.3f}",
                f"{item['ndcg_at_k']:.3f}",
                f"{item.get('empty_rate', 0.0):.3f}",
                f"{item.get('in_pool_block', 0.0):.3f}",
                f"{item.get('in_pool20', 0.0):.3f}",
                f"{item['duplicate_rate']:.3f}",
                f"{item.get('median_ms', 0.0):.1f}",
                _delta_cell(item, "recall").removesuffix(" |"),
                _delta_cell(item, "mrr").removesuffix(" |"),
                _delta_cell(item, "ndcg").removesuffix(" |"),
                _delta_cell(item, "in_pool_block").removesuffix(" |"),
                _delta_cell(item, "anchored_mrr").removesuffix(" |"),
                _delta_cell(item, "expansion_recall").removesuffix(" |"),
                _delta_cell(item, "filter_mrr").removesuffix(" |"),
                _delta_cell(item, "intent_mrr").removesuffix(" |"),
            ]
            if has_chunks:
                cells.append(str(item.get("chunks", "")))
            if has_jitter:
                cells.append(f"{item.get('jitter', {}).get('mrr_at_k', 0.0):.3f}")
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    type_rows = [
        row for row in rows if row.get("by_type") and row["corpus"].endswith("/docs")
    ]
    if type_rows:
        lines += [
            "## query types (docs)",
            "",
            "| 变体 | 方法 | 类型 | 题数 | recall@5 | MRR@5 | 空结果率 |",
            "|---|---|---|---|---|---|---|",
        ]
        buckets: dict[tuple[str, str, str, str], dict[str, float]] = {}
        for row in type_rows:
            for qtype, metrics in row["by_type"].items():
                key = (row["group"], row["name"], row["method"], qtype)
                acc = buckets.setdefault(
                    key, {"queries": 0.0, "recall": 0.0, "mrr": 0.0, "empty": 0.0}
                )
                acc["queries"] += metrics["queries"]
                acc["recall"] += metrics["recall_at_k"] * metrics["queries"]
                acc["mrr"] += metrics["mrr_at_k"] * metrics["queries"]
                acc["empty"] += metrics["empty_rate"] * metrics["queries"]
        for (group, name, method, qtype), acc in sorted(buckets.items()):
            n = acc["queries"]
            lines.append(
                f"| {name} | {method} | {qtype} | {n:.0f} | {acc['recall'] / n:.3f} "
                f"| {acc['mrr'] / n:.3f} | {acc['empty'] / n:.3f} |"
            )
        lines.append("")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "sweep.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "sweep.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _diagnose_anchors(
    data_dir: Path,
    manifest_path: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Measure how often queries anchor to mined API names per query type."""
    from libref.db import open_db
    from libref.store.retriever.features import _mined_api_names
    from tests.e2e.bench.evaluate import (
        _load,
        _snippet_funnel,
        _usage_eligibility,
        _version_id,
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    judgments = _load()
    conn = open_db(data_dir / "bench.db")
    out: dict[str, Any] = {"corpora": {}}
    try:
        for name, info in manifest["fixtures"].items():
            if name not in judgments or info.get("tier") == "pool":
                continue
            scope = {
                "library": info["library"],
                "version": info["version"],
                "ecosystem": info["ecosystem"],
            }
            version_id = _version_id(conn, scope)
            names = _mined_api_names(conn, [version_id])
            by_type: dict[str, dict[str, Any]] = {}
            by_intent: dict[str, dict[str, Any]] = {}
            for entry in judgments[name]:
                qtype = str(entry["type"])
                bucket = by_type.setdefault(
                    qtype,
                    {
                        "queries": 0,
                        "anchored": 0,
                        "expansion_eligible": 0,
                        "filter_triggered": 0,
                        "examples": [],
                    },
                )
                bucket["queries"] += 1
                effective = {} if entry.get("scope") == "global" else scope
                anchored, expansion, triggered = _usage_eligibility(
                    conn, str(entry["query"]), effective
                )
                if anchored:
                    bucket["anchored"] += 1
                    if qtype in ("semantic", "cjk") and len(bucket["examples"]) < 5:
                        bucket["examples"].append({"id": entry["id"]})
                if expansion:
                    bucket["expansion_eligible"] += 1
                if triggered:
                    bucket["filter_triggered"] += 1
                intent_bucket = by_intent.setdefault(
                    str(entry.get("intent") or "none"),
                    {
                        "queries": 0,
                        "anchored": 0,
                        "expansion_eligible": 0,
                        "filter_triggered": 0,
                    },
                )
                intent_bucket["queries"] += 1
                if anchored:
                    intent_bucket["anchored"] += 1
                if expansion:
                    intent_bucket["expansion_eligible"] += 1
                if triggered:
                    intent_bucket["filter_triggered"] += 1
            out["corpora"][name] = {
                "api_names": len(names),
                "snippet_funnel": _snippet_funnel(conn, version_id),
                "by_type": by_type,
                "by_intent": by_intent,
            }
    finally:
        conn.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "diagnostics.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out


def main() -> int:
    args = _parse_args()
    groups = set(args.group) if args.group else None
    data_dir = Path(args.data)
    manifest_path = Path(args.manifest) if args.manifest else data_dir / "manifest.json"
    out_dir = Path(args.out)
    variants = _load_variants(args.variants)
    rows = _run_retrieval_variants(
        data_dir,
        manifest_path,
        groups,
        args.real,
        args.repeat,
        variants,
        Path(args.vector_cache) if args.vector_cache else None,
    )
    if args.variants is None:
        rows += _run_chunking_variants(groups, args.real)
    path = _write(out_dir, rows)
    if args.diagnose:
        _diagnose_anchors(data_dir, manifest_path, out_dir)
    print(f"sweep: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
