"""Mining-aware retrieval scoring: query-anchored coverage in pure memory.

Takes already-fetched patterns and clusters, never touches the database.
Popularity priors and lexical content matching are not score inputs.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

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
    """
    full, toks = content_idents(query or "")
    if not full and not toks:
        return []
    return sorted(name for name in api_names if name_hit(name, full, toks))


def conditional_coverage_for_entities(
    entities: list[str],
    anchors: Iterable[str],
    plist: list[tuple[list[str], int]],
    clusters: list[set[str]] | None = None,
) -> float:
    """Coverage of query-anchored patterns and clusters by a block's aligned entities.

    Only patterns containing at least one query API anchor qualify; their maximum
    support fixes the normalization ceiling for the whole query. Entity alignment
    is the sole evidence path, never body-text regex matching.
    """
    anchor_set = set(anchors)
    have = set(entities)
    if not anchor_set or not have:
        return 0.0
    qualifying = [
        (names, support)
        for names, support in plist
        if any(pattern_contains_all(names, [anchor]) for anchor in anchor_set)
    ]
    ceiling = max((support for _, support in qualifying), default=0)
    if ceiling <= 0:
        return 0.0
    best = 0.0
    for names, support in qualifying:
        members = set(names)
        if not members:
            continue
        coverage = len(have & members) / len(members)
        best = max(best, (support / ceiling) * coverage)
    for members in clusters or ():
        if len(members) < 2 or not any(
            pattern_contains_all(list(members), [anchor]) for anchor in anchor_set
        ):
            continue
        best = max(best, len(have & members) / len(members))
    return best


def pattern_contains_all(names: list[str], wanted: list[str]) -> bool:
    """Whether a mined pattern covers every requested API."""
    if not wanted:
        return True
    have = set(names)
    return all(w in have for w in wanted)


def capped_alpha(base_alpha: float, reusability: float) -> float:
    """Health-gated weighting cap: no reuse means no mining bonus."""
    if base_alpha <= 0 or reusability <= 0:
        return 0.0
    return base_alpha
