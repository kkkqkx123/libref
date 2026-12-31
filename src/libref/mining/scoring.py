"""Mining-aware retrieval scoring: query-anchored coverage in pure memory.

Takes already-fetched patterns and clusters, never touches the database.
Popularity priors and lexical content matching are not score inputs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping

_IDENT_RE = re.compile(r"[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+")
_TOKEN_RE = re.compile(r"[A-Za-z_][\w]*")


def content_idents(content: str) -> tuple[set[str], set[str]]:
    """Extract dotted identifier full names and token sets from a block."""
    full = set(_IDENT_RE.findall(content or ""))
    toks = set(_TOKEN_RE.findall(content or ""))
    return full, toks


def name_hit(name: str, full: set[str], toks: set[str]) -> bool:
    """Match a qualified name against full names or token boundaries."""
    if name in full or name in toks:
        return True
    short = name.rsplit(".", 1)[-1]
    return short in toks


def query_api_anchors(query: str, api_names: Iterable[str]) -> list[str]:
    """Qualified API names explicitly mentioned in a query.

    Matching happens against known mined API names, so ordinary query words never
    become anchors and a query without API mentions yields an empty intent gate.
    A bare tail token only anchors when that tail belongs to exactly one
    vocabulary name: generic tails shared by many APIs (error, config, model
    families) carry no identity and must not anchor a query by accident.
    Qualified full-name mentions always anchor.
    """
    full, toks = content_idents(query or "")
    if not full and not toks:
        return []
    names = list(api_names)
    tail_owners: dict[str, list[str]] = {}
    for name in names:
        tail_owners.setdefault(name.rsplit(".", 1)[-1], []).append(name)
    anchors: list[str] = []
    for name in names:
        if name in full or name in toks:
            anchors.append(name)
            continue
        tail = name.rsplit(".", 1)[-1]
        if tail in toks and len(tail_owners.get(tail, ())) == 1:
            anchors.append(name)
    return sorted(anchors)


def conditional_coverage_for_entities(
    entities: list[str] | Mapping[str, float],
    anchors: Iterable[str],
    plist: list[tuple[list[str], int]],
    clusters: list[set[str]] | None = None,
) -> float:
    """Support-weighted coverage of query-anchored patterns by a block's entities.

    Only patterns containing at least one query API anchor qualify; the bonus
    is the support-weighted mean of per-pattern coverage, so one frequent pair
    cannot saturate it and every qualifying pattern contributes in proportion
    to its corroboration. Clusters carry no support and never contribute to
    scoring; they remain expansion companions only. Entity evidence is either
    a name list (weight 1.0 each) or a name-to-confidence mapping. Alignment
    is the sole evidence path, never body-text regex matching.
    """
    del clusters
    anchor_set = set(anchors)
    if not anchor_set:
        return 0.0
    if isinstance(entities, Mapping):
        weights = {str(k): float(v) for k, v in entities.items() if float(v) > 0}
    else:
        weights = {str(name): 1.0 for name in entities}
    if not weights:
        return 0.0
    weighted_sum = 0.0
    support_sum = 0.0
    for names, support in plist:
        if support <= 0 or not names:
            continue
        if not any(pattern_contains_all(names, [anchor]) for anchor in anchor_set):
            continue
        members = set(names)
        coverage = sum(weights.get(member, 0.0) for member in members) / len(members)
        weighted_sum += support * coverage
        support_sum += support
    if support_sum <= 0:
        return 0.0
    return weighted_sum / support_sum


def pattern_contains_all(names: list[str], wanted: list[str]) -> bool:
    """Whether a mined pattern covers every requested API."""
    if not wanted:
        return True
    have = set(names)
    return all(w in have for w in wanted)


def capped_alpha(base_alpha: float, reusability: float) -> float:
    """Health-scaled weighting: the bonus grows smoothly with mean pattern reuse.

    ``reusability`` is log(mean support) over the qualifying patterns, so the
    scale saturates toward the full base alpha as corroboration grows and is
    exactly zero when there is no reusable pattern at all.
    """
    if base_alpha <= 0 or reusability <= 0:
        return 0.0
    return base_alpha * (1.0 - math.exp(-reusability))
