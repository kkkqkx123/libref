"""Offline threshold calibration: Pareto frontier plus repeat-run variance.

The script only reads a candidate grid produced by the frozen benchmark replay
and writes a report. It never opens a business database and never writes a
retrieval gate. Objective weights are fixed here so a run cannot tune them.

Grid format::

    {
      "judgment_version": "...",
      "variance_limit": 0.02,
      "candidates": [
        {"name": "default", "ranking": 0.71, "coverage": 0.4,
         "runs": [{"ranking": 0.71, "coverage": 0.4}, ...]}
      ]
    }
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

OBJECTIVE_WEIGHTS = {"ranking": 0.8, "coverage": 0.2}

__all__ = [
    "OBJECTIVE_WEIGHTS",
    "frontier",
    "load_grid",
    "objective",
    "stability_table",
]


def objective(candidate: dict[str, Any]) -> float:
    """Ranking is primary; annotation coverage only breaks close ties."""
    return round(
        OBJECTIVE_WEIGHTS["ranking"] * float(candidate["ranking"])
        + OBJECTIVE_WEIGHTS["coverage"] * float(candidate["coverage"]),
        6,
    )


def frontier(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates not dominated on both raw metrics, in deterministic order."""
    kept: list[dict[str, Any]] = []
    for candidate in candidates:
        if any(
            other is not candidate
            and float(other["ranking"]) >= float(candidate["ranking"])
            and float(other["coverage"]) >= float(candidate["coverage"])
            and (
                float(other["ranking"]) > float(candidate["ranking"])
                or float(other["coverage"]) > float(candidate["coverage"])
            )
            for other in candidates
        ):
            continue
        kept.append(candidate)
    kept.sort(key=lambda item: (-objective(item), str(item["name"])))
    return kept


def stability_table(
    candidates: list[dict[str, Any]], *, variance_limit: float
) -> tuple[list[dict[str, Any]], list[str]]:
    """Mean and population variance per repeat metric; over-limit candidates are rejected."""
    rows: list[dict[str, Any]] = []
    rejected: list[str] = []
    for candidate in sorted(candidates, key=lambda item: str(item["name"])):
        runs = candidate.get("runs") or []
        row: dict[str, Any] = {"name": candidate["name"], "runs": len(runs)}
        unstable = False
        for metric in OBJECTIVE_WEIGHTS:
            values = [float(run[metric]) for run in runs]
            mean = statistics.fmean(values) if values else float(candidate[metric])
            variance = statistics.pvariance(values) if len(values) > 1 else 0.0
            row[f"{metric}_mean"] = round(mean, 6)
            row[f"{metric}_variance"] = round(variance, 6)
            unstable |= variance > variance_limit
        row["rejected"] = unstable
        rows.append(row)
        if unstable:
            rejected.append(str(candidate["name"]))
    return rows, rejected


def load_grid(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("candidates"), list):
        raise TypeError("grid must contain a candidates list")
    for candidate in data["candidates"]:
        for metric in OBJECTIVE_WEIGHTS:
            if metric not in candidate:
                raise ValueError(f"candidate {candidate.get('name')} lacks {metric}")
    return data


def _write_report(out_dir: Path, data: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates = data["candidates"]
    limit = float(data.get("variance_limit", 0.0))
    stable, rejected = stability_table(candidates, variance_limit=limit)
    eligible = [item for item in candidates if str(item["name"]) not in set(rejected)]
    ranked = frontier(eligible)
    report = {
        "judgment_version": str(data.get("judgment_version") or ""),
        "objective_weights": OBJECTIVE_WEIGHTS,
        "variance_limit": limit,
        "frontier": [item["name"] for item in ranked],
        "frontier_scores": [objective(item) for item in ranked],
        "rejected": rejected,
        "rerank_forms_compared": ["replace_head", "hybrid", "order_only"],
        "document_weight": 0.0,
        "variance": stable,
    }
    (out_dir / "calibration.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Threshold calibration",
        "",
        f"Judgment version: {report['judgment_version']}",
        "",
        "Common values on the Pareto frontier: "
        + (", ".join(str(name) for name in report["frontier"]) or "none"),
        "",
        "Rejected by repeat variance: " + (", ".join(rejected) or "none"),
        "",
        "| Candidate | Ranking mean | Ranking variance | Coverage mean | Coverage variance |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in stable:
        lines.append(
            f"| {row['name']} | {row['ranking_mean']} | {row['ranking_variance']}"
            f" | {row['coverage_mean']} | {row['coverage_variance']} |"
        )
    (out_dir / "calibration.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("grid", type=Path, help="candidate grid JSON")
    parser.add_argument("--out", type=Path, required=True, help="report directory")
    args = parser.parse_args()
    _write_report(args.out, load_grid(args.grid))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
