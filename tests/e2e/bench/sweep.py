"""Parameter sweep over the real-project benchmark dataset.

Answers "how should the knobs be set" with measurements instead of intuition:
retrieval-time knobs are swept over the existing dataset, indexing-time knobs
(chunk budgets) rebuild their own dataset because chunking happens at build
time.

Usage:
    uv run python -m tests.e2e.bench.sweep [--out DIR] [--group NAME]... [--real]
        [--data DIR] [--manifest PATH] [--variants PATH] [--split dev|test]
        [--repeat N] [--diagnose]

Without `--real` the vector and rerank endpoints are the deterministic stand-ins;
with it they are the real models from the repository environment file, which is
what makes the fusion and rerank knobs calibrated rather than merely wired.

`--variants` replaces the retrieval variant table for threshold grids and sub-arms,
`--split test` evaluates the held-out half, `--repeat N` measures run-to-run jitter,
and `--diagnose` records query anchor coverage per corpus and query type.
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
        "--split",
        choices=("dev", "test"),
        default="dev",
        help="judgment half to score (dev for tuning, test for gate checks)",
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
    return variants


def _fixture_ids(fixtures: dict[str, Any], kinds: tuple[str, ...]) -> list[str]:
    """Fixture ids of the requested kinds, in manifest order."""
    return [name for name, info in fixtures.items() if info["kind"] in kinds]


def _run_retrieval_variants(
    data_dir: Path,
    manifest_path: Path,
    groups: set[str] | None,
    real: bool,
    split: str,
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
    judgments = _split_only(_load(), split)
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
    series: dict[tuple[str, str, str, str], dict[str, list[float]]] = {}
    try:
        for variant in variants:
            if groups and variant["group"] not in groups:
                continue
            model = real_settings if real else bench_settings
            settings = model(data_dir / "bench.db", **variant["overrides"])
            started = time.monotonic()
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
                                5,
                                embedder=embedder,
                                vectors=vectors,
                                rerank=rerank,
                                methods=variant["methods"],
                            )
                        )
                    )
                summary = _aggregate(repeats[-1], 5)
                for method in variant["methods"]:
                    metrics = summary[method][split]
                    series[(variant["group"], variant["name"], corpus, method)] = (
                        _series(repeats[-1][method], 5)
                    )
                    by_type = {
                        name: {
                            "queries": item["queries"],
                            "recall_at_k": item["recall_at_k"],
                            "mrr_at_k": item["mrr_at_k"],
                            "empty_rate": item["empty_rate"],
                        }
                        for name, item in summary[method]["by_type"].items()
                    }
                    jitter = _jitter(repeats, method)
                    rows.append(
                        {
                            "group": variant["group"],
                            "name": variant["name"],
                            "split": split,
                            "corpus": corpus,
                            "method": method,
                            "recall_at_k": metrics["recall_at_k"],
                            "mrr_at_k": metrics["mrr_at_k"],
                            "ndcg_at_k": metrics["ndcg_at_k"],
                            "empty_rate": metrics["empty_rate"],
                            "in_pool": _in_pool_rate(repeats[-1][method]),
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


def _run_chunking_variants(
    groups: set[str] | None, real: bool, split: str
) -> list[dict[str, Any]]:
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

    judgments = _split_only(_load(), split)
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
    series: dict[tuple[str, str, str, str], dict[str, list[float]]] = {}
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
                    metrics = summary[method][split]
                    series[(variant["group"], variant["name"], docs_id, method)] = (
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


def _split_only(
    judgments: dict[str, list[dict[str, Any]]], split: str
) -> dict[str, Any]:
    """Read only the requested half: dev for tuning, test for gate checks."""
    return {
        corpus: [entry for entry in entries if entry["split"] == split]
        for corpus, entries in judgments.items()
    }


def _answerable_rows(evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        row
        for name, group in evaluation["by_type"].items()
        if name != "absent"
        for row in group
    ]


def _in_pool_rate(evaluation: dict[str, Any]) -> float:
    """Share of answerable queries whose target appears in the candidate pool."""
    rows = _answerable_rows(evaluation)
    return sum(1.0 for row in rows if row.get("in_pool")) / max(1, len(rows))


def _jitter(repeats: list[dict[str, Any]], method: str) -> dict[str, float]:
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
                    sum(per_query(row, 5)[key.removesuffix("_at_k")] for row in rows)
                    / max(1, len(rows))
                )
        out[key] = max(values) - min(values)
    return out


def _series(evaluation: dict[str, Any], k: int) -> dict[str, list[float]]:
    from tests.e2e.bench.metrics import metric_series

    rows = _answerable_rows(evaluation)
    values = metric_series(rows, k)
    values["empty_rate"] = [1.0 if row.get("count", 0) == 0 else 0.0 for row in rows]
    values["in_pool"] = [1.0 if row.get("in_pool") else 0.0 for row in rows]
    return values


def _annotate(
    rows: list[dict[str, Any]],
    series: dict[tuple[str, str, str, str], dict[str, list[float]]],
) -> None:
    """Attach each variant's difference against its group's shipped default.

    Recall and MRR are both carried: a weight change usually moves ranks inside
    the top k, which recall cannot see, while an indexing change moves recall.
    """
    from tests.e2e.bench.metrics import paired_delta

    baseline: dict[str, str] = {}
    for row in rows:
        baseline.setdefault(row["group"], row["name"])
    for row in rows:
        base_name = baseline[row["group"]]
        key = (row["group"], row["name"], row["corpus"], row["method"])
        base_key = (row["group"], base_name, row["corpus"], row["method"])
        if key not in series or base_key not in series:
            continue
        for metric in ("recall", "mrr", "ndcg", "empty_rate", "in_pool"):
            delta = paired_delta(series[key][metric], series[base_key][metric])
            row[f"delta_{metric}"] = delta["delta"]
            row[f"delta_{metric}_lo"] = delta["lo"]
            row[f"delta_{metric}_hi"] = delta["hi"]
            row[f"{metric}_significant"] = delta["significant"]


def _delta_cell(item: dict[str, Any], metric: str) -> str:
    return (
        f"{item.get('delta_' + metric, 0.0):+.3f} "
        f"[{item.get('delta_' + metric + '_lo', 0.0):+.3f}, "
        f"{item.get('delta_' + metric + '_hi', 0.0):+.3f}] "
        f"| {'是' if item.get(metric + '_significant') else '否'} |"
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
        header = (
            "| 变体 | 语料 | 方法 | recall@5 | MRR@5 | nDCG@5 | 空结果率 | 池命中 "
            "| 重复率 | Δrecall [95%] | 显著 | ΔMRR [95%] | 显著 "
            "| Δ空结果率 [95%] | 显著 | Δ池命中 [95%] | 显著 |"
        )
        separator = (
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
        )
        if has_chunks:
            header += " 块数 |"
            separator += "---|"
        if has_jitter:
            header += " 三次抖动 |"
            separator += "---|"
        lines += [header, separator]
        for item in items:
            line = (
                f"| {item['name']} | {item['corpus']} | {item['method']} "
                f"| {item['recall_at_k']:.3f} | {item['mrr_at_k']:.3f} "
                f"| {item['ndcg_at_k']:.3f} | {item.get('empty_rate', 0.0):.3f} "
                f"| {item.get('in_pool', 0.0):.3f} | {item['duplicate_rate']:.3f} "
                + _delta_cell(item, "recall")
                + _delta_cell(item, "mrr")
                + _delta_cell(item, "empty_rate")
                + _delta_cell(item, "in_pool")
            )
            if has_chunks:
                line += f" {item.get('chunks', '')} |"
            if has_jitter:
                jitter = item.get("jitter", {})
                line += f" {jitter.get('mrr_at_k', 0.0):.3f} |"
            lines.append(line)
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
    split: str,
) -> dict[str, Any]:
    """Measure how often dev/test queries anchor to mined API names per query type."""
    from libref.db import open_db
    from libref.mining.scoring import query_api_anchors
    from libref.store.retriever.features import _mined_api_names
    from tests.e2e.bench.evaluate import _load, _version_id

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    judgments = _split_only(_load(), split)
    conn = open_db(data_dir / "bench.db")
    out: dict[str, Any] = {"split": split, "corpora": {}}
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
            for entry in judgments[name]:
                qtype = str(entry["type"])
                bucket = by_type.setdefault(
                    qtype, {"queries": 0, "anchored": 0, "examples": []}
                )
                bucket["queries"] += 1
                anchors = query_api_anchors(entry["query"], names)
                if anchors:
                    bucket["anchored"] += 1
                    if qtype in ("semantic", "cjk") and len(bucket["examples"]) < 5:
                        bucket["examples"].append(
                            {"id": entry["id"], "anchors": anchors}
                        )
            out["corpora"][name] = {"api_names": len(names), "by_type": by_type}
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
        args.split,
        args.repeat,
        variants,
        Path(args.vector_cache) if args.vector_cache else None,
    )
    if args.variants is None:
        rows += _run_chunking_variants(groups, args.real, args.split)
    path = _write(out_dir, rows)
    if args.diagnose:
        _diagnose_anchors(data_dir, manifest_path, out_dir, args.split)
    print(f"sweep: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
