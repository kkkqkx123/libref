"""API grouping: hierarchical merging by scope overlap, distinguishing co-use from interchangeability.

Pure in-memory algorithm; persistence is orchestrated by services. Each scope
set contributes one vote to a pair; both Jaccard overlap and smoothed lift can
serve as the link score. Bootstrap grouping is report-only.
"""

from __future__ import annotations

import random
from typing import Any, Literal

from libref.mining.cooccur import cooccur_matrix, cooccur_strength

__all__ = ["cluster_apis", "stability_report"]

LinkMetric = Literal["jaccard", "lift"]


def _scope_facts(
    scope_sets: list[set[str]],
) -> tuple[dict[str, int], dict[tuple[str, str], int]]:
    occ: dict[str, int] = {}
    pair: dict[tuple[str, str], int] = {}
    for names in scope_sets:
        cleaned = sorted({n for n in names if n})
        for name in cleaned:
            occ[name] = occ.get(name, 0) + 1
        for i in range(len(cleaned)):
            for j in range(i + 1, len(cleaned)):
                key = (cleaned[i], cleaned[j])
                pair[key] = pair.get(key, 0) + 1
    return occ, pair


class _DisjointSet:
    def __init__(self, names: dict[str, int]) -> None:
        self.parent = {name: name for name in names}

    def find(self, name: str) -> str:
        while self.parent[name] != name:
            self.parent[name] = self.parent[self.parent[name]]
            name = self.parent[name]
        return name

    def union(self, first: str, second: str) -> None:
        left, right = self.find(first), self.find(second)
        if left == right:
            return
        if left > right:
            left, right = right, left
        self.parent[right] = left


def _components(
    scope_sets: list[set[str]],
    threshold: float,
    metric: LinkMetric,
) -> tuple[dict[str, int], dict[tuple[str, str], float], list[list[str]]]:
    occ, pair = _scope_facts(scope_sets)
    strength = cooccur_strength(scope_sets)
    scores: dict[tuple[str, str], float] = {}
    for key, inter in sorted(pair.items()):
        if metric == "lift":
            score = float(strength[key]["lift"])
        else:
            union_size = occ[key[0]] + occ[key[1]] - inter
            score = inter / union_size if union_size else 0.0
        scores[key] = score
    groups = _DisjointSet(occ)
    for (first, second), score in sorted(scores.items()):
        if score >= threshold:
            groups.union(first, second)
    members: dict[str, list[str]] = {}
    for name in sorted(occ):
        members.setdefault(groups.find(name), []).append(name)
    return occ, scores, sorted(members.values(), key=lambda group: group[0])


def cluster_apis(
    scope_sets: list[set[str]],
    *,
    threshold: float = 0.15,
    min_size: int = 2,
    metric: LinkMetric = "jaccard",
    rescue_singletons: bool = False,
    rescue_min_strength: float = 2.0,
) -> list[dict[str, Any]]:
    """Group APIs by link score and connected components, deterministically.

    Discarded small components are kept only when every internal pair clears
    the rescue strength; rescued rows carry a marker for read-model display and
    never enter the ordinary ranking.
    """
    if metric not in ("jaccard", "lift"):
        raise ValueError(f"unsupported cluster metric: {metric}")
    occ, scores, components = _components(scope_sets, threshold, metric)
    out: list[dict[str, Any]] = []
    for members in components:
        rescued = False
        if len(members) < min_size:
            if not (
                rescue_singletons
                and len(members) >= 2
                and all(
                    scores.get((first, second), 0.0) >= rescue_min_strength
                    for index, first in enumerate(members)
                    for second in members[index + 1 :]
                )
            ):
                continue
            rescued = True
        ordered = sorted(members)
        representative = min(ordered, key=lambda name: (-occ[name], name))
        out.append(
            {
                "members": ordered,
                "representative": representative,
                "size": len(ordered),
                "rare_strong": rescued,
            }
        )
    out.sort(
        key=lambda group: (
            bool(group["rare_strong"]),
            -int(group["size"]),
            group["members"],
        )
    )
    for index, group in enumerate(out):
        group["cluster_id"] = index
    return out


def stability_report(
    scope_sets: list[set[str]],
    *,
    threshold: float = 0.15,
    metric: LinkMetric = "jaccard",
    samples: int = 20,
    seed: int = 1,
) -> dict[tuple[str, str], float]:
    """Bootstrap probability that each observed pair lands in one component.

    This is a calibration report input only; online rebuilds never pay for it.
    """
    pairs = sorted(cooccur_matrix(scope_sets))
    if not pairs or samples <= 0:
        return {}
    rng = random.Random(seed)
    hits = {key: 0 for key in pairs}
    for _ in range(samples):
        draw = [rng.choice(scope_sets) for _ in scope_sets]
        _occ, _scores, components = _components(draw, threshold, metric)
        together = {
            (first, second)
            for group in components
            for index, first in enumerate(sorted(group))
            for second in sorted(group)[index + 1 :]
        }
        for key in pairs:
            if key in together:
                hits[key] += 1
    return {key: round(count / samples, 4) for key, count in sorted(hits.items())}
