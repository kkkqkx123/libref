"""Scope-level co-occurrence counting, invoked on demand independently of the main mining path."""

from __future__ import annotations

from itertools import combinations
from math import log2

__all__ = [
    "build_scope_sets",
    "cooccur_matrix",
    "cooccur_strength",
    "scope_key",
]


def scope_key(caller_file: str, caller: str | None) -> str:
    """Scope key: file plus enclosing caller, consistent with the retrieval-side grouping convention."""
    return f"{caller_file}\0{caller or ''}"


def build_scope_sets(rows: list[tuple[str, str, str | None]]) -> list[set[str]]:
    """Build scope sets from call rows: each row is a qualified name plus file plus enclosing caller."""
    grouped: dict[str, set[str]] = {}
    for name, caller_file, caller in rows:
        if not name:
            continue
        grouped.setdefault(scope_key(caller_file, caller), set()).add(name)
    return list(grouped.values())


def cooccur_matrix(scope_sets: list[set[str]]) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    for names in scope_sets:
        for first, second in combinations(sorted(names), 2):
            key = (first, second)
            counts[key] = counts.get(key, 0) + 1
    return counts


def cooccur_strength(
    scope_sets: list[set[str]],
) -> dict[tuple[str, str], dict[str, float | int]]:
    """Raw pair counts plus Laplace-smoothed PMI and lift, normalized by scope count.

    Raw counts stay available for audit; ranking and grouping may use the
    smoothed signals without a divide-by-zero on sparse pairs.
    """
    total = len(scope_sets)
    occurrence: dict[str, int] = {}
    for names in scope_sets:
        for name in sorted({n for n in names if n}):
            occurrence[name] = occurrence.get(name, 0) + 1
    strength: dict[tuple[str, str], dict[str, float | int]] = {}
    for key, raw in sorted(cooccur_matrix(scope_sets).items()):
        p_a = (occurrence[key[0]] + 1) / (total + 1)
        p_b = (occurrence[key[1]] + 1) / (total + 1)
        p_pair = (raw + 1) / (total + 1)
        ratio = p_pair / (p_a * p_b)
        strength[key] = {
            "raw": raw,
            "pmi": round(log2(ratio), 6),
            "lift": round(ratio, 6),
        }
    return strength
