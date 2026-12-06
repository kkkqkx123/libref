"""Usage facet aggregation and selection: masked shapes, call forms, order buckets, guards.

Pure in-memory algorithms; persistence is orchestrated by services. Each input
row describes one kept call instance; outputs are facet rows ready for bulk
persistence. Guard detection is a syntax-level approximation and stays silent
when the input carries no signal.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from libref.mining.idiom import mask_arg

__all__ = [
    "FACET_ARG_SHAPE",
    "FACET_CALL_ORDER",
    "FACET_CALL_SHAPE",
    "FACET_COMBO",
    "FACET_GUARD",
    "FacetList",
    "aggregate_facets",
    "expand_candidates",
    "facet_callee",
    "mask_call_shape",
    "order_bucket",
    "score_facet_row",
    "select_facets",
    "split_shape_value",
]


@dataclass
class _Bucket:
    """Call count plus the scopes that produced it."""

    calls: int = 0
    scopes: set[str] = field(default_factory=set)


class FacetList(list):
    """Facet rows with a separate drop count for health reads.

    Behaves as a plain list of rows; the extra count records candidates
    rejected by budget, truncation, or gain filtering.
    """

    def __init__(self, rows=None, *, dropped: int = 0) -> None:
        super().__init__(rows or [])
        self.dropped = int(dropped)


FACET_ARG_SHAPE = "arg_shape"
FACET_CALL_SHAPE = "call_shape"
FACET_CALL_ORDER = "call_order"
FACET_COMBO = "arg_shape_call_shape"
FACET_GUARD = "guard"

_CHECK_PREFIXES = ("check", "assert", "verify", "ensure", "validate")

_PAIR_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("open", "close"),
    ("create", "destroy"),
    ("new", "delete"),
    ("new", "free"),
    ("alloc", "free"),
    ("malloc", "free"),
    ("lock", "unlock"),
    ("acquire", "release"),
    ("begin", "end"),
    ("begin", "commit"),
    ("begin", "rollback"),
    ("init", "cleanup"),
    ("start", "stop"),
)


def mask_call_shape(callee: str, args: list[Any] | tuple[Any, ...] | None) -> str:
    """Masked call shape used as the human-readable facet value."""
    masked = ", ".join(mask_arg(str(a)) for a in (args or []))
    return f"{callee}({masked})"


def facet_callee(value: str) -> str:
    """Owning callee of a facet value, independent of the dimension encoding."""
    text = str(value or "")
    cuts = [pos for pos in (text.find("("), text.find("@")) if pos >= 0]
    return text[: min(cuts)] if cuts else text


def split_shape_value(value: str) -> tuple[str, str]:
    """Split an arg-shape value into its callee and masked-shape parts."""
    text = str(value or "")
    head, sep, tail = text.partition("(")
    if not sep:
        return text, ""
    return head, "(" + tail


def order_bucket(rank: int, total: int) -> str:
    """Position bucket of one call inside its ordered sample."""
    if total <= 1:
        return "first"
    ratio = rank / total
    if ratio < 1.0 / 3.0:
        return "first"
    if ratio < 2.0 / 3.0:
        return "middle"
    return "last"


def _call_sort_key(call: dict[str, Any]) -> tuple[int, int, int, str]:
    """Stable order: line, call order, byte offset, then callee name."""
    byte = call.get("start") or call.get("start_byte") or call.get("byte_start") or 0
    return (
        int(call.get("line") or 0),
        int(call.get("order") or 0),
        int(byte or 0),
        str(call.get("callee") or ""),
    )


def _short_name(callee: str) -> str:
    return str(callee or "").rsplit(".", 1)[-1].lower()


def _parent_path(callee: str) -> str:
    text = str(callee or "")
    head, _, _ = text.rpartition(".")
    return head


def _guard_pairs(
    scope_calls: list[dict[str, Any]], max_distance: int
) -> list[tuple[str, str]]:
    """Paired open/close usage inside one scope and within one line distance bound."""
    hits: list[tuple[str, str]] = []
    by_parent: dict[str, list[dict[str, Any]]] = {}
    for call in scope_calls:
        name = str(call.get("callee") or "")
        if name:
            by_parent.setdefault(_parent_path(name), []).append(call)
    for calls in by_parent.values():
        shorts = {str(c["callee"]): _short_name(str(c["callee"])) for c in calls}
        for first, second in _PAIR_SUFFIXES:
            openers = [
                name
                for name, short in shorts.items()
                if short == first or short.endswith("_" + first)
            ]
            closers = [
                name
                for name, short in shorts.items()
                if short == second or short.endswith("_" + second)
            ]
            for opener in openers:
                for closer in closers:
                    if opener == closer:
                        continue
                    lines_a = [
                        int(c.get("line") or 0)
                        for c in calls
                        if str(c["callee"]) == opener
                    ]
                    lines_b = [
                        int(c.get("line") or 0)
                        for c in calls
                        if str(c["callee"]) == closer
                    ]
                    if any(
                        max_distance <= 0 or abs(left - right) <= max_distance
                        for left in lines_a
                        for right in lines_b
                    ):
                        hits.append((opener, closer))
    return sorted(set(hits))


def _guard_checks(
    scope_calls: list[dict[str, Any]], max_distance: int
) -> list[tuple[str, str]]:
    """Check-then-use hints: a bounded-distance checker before the target in one scope."""
    hits: list[tuple[str, str]] = []
    ordered = sorted(scope_calls, key=_call_sort_key)
    for pos, call in enumerate(ordered):
        checker = str(call.get("callee") or "")
        if not any(
            _short_name(checker) == stem or _short_name(checker).startswith(stem + "_")
            for stem in _CHECK_PREFIXES
        ):
            continue
        parent = _parent_path(checker)
        check_line = int(call.get("line") or 0)
        for later in ordered[pos + 1 :]:
            target = str(later.get("callee") or "")
            if not target or target == checker or _parent_path(target) != parent:
                continue
            distance = int(later.get("line") or 0) - check_line
            if distance < 0 or (max_distance > 0 and distance > max_distance):
                continue
            hits.append((target, checker))
    return hits


def aggregate_facets(
    rows: list[dict[str, Any]],
    *,
    guard_enabled: bool = False,
    candidate_budget: int = 500,
    topn: int = 50,
    min_gain: float = 0.0,
    guard_max_line_distance: int = 0,
    lift_smoothing: float = 0.0,
) -> FacetList:
    """Aggregate kept calls into facet rows with scopes deduplicated.

    Selection runs candidate expansion, then contribution filtering, then
    per-layer truncation. The budget caps the candidate scale, topn caps the
    retained rows per layer, and min_gain cuts long-tail noise. Ordering is
    deterministic by call count then value; rejected candidates are counted
    separately in the returned drop count.
    """
    counts: dict[tuple[str, str], _Bucket] = {}

    def _bump(facet: str, value: str, scope: str) -> None:
        if not value:
            return
        slot = counts.get((facet, value))
        if slot is None:
            slot = _Bucket()
            counts[(facet, value)] = slot
        slot.calls += 1
        if scope:
            slot.scopes.add(scope)

    by_scope: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        callee = str(row.get("callee") or "")
        if not callee:
            continue
        scope = str(row.get("scope") or "")
        masked = mask_call_shape(callee, row.get("args"))
        _bump(FACET_ARG_SHAPE, masked, scope)
        relation = str(row.get("relation") or "direct")
        _bump(FACET_CALL_SHAPE, f"{callee}@{relation}", scope)
        by_scope.setdefault(scope, []).append(row)
    for scope, calls in by_scope.items():
        ordered = sorted(calls, key=_call_sort_key)
        total = len(ordered)
        for rank, call in enumerate(ordered):
            callee = str(call.get("callee") or "")
            if callee:
                _bump(FACET_CALL_ORDER, f"{callee}@{order_bucket(rank, total)}", scope)
        if guard_enabled and scope:
            for opener, closer in _guard_pairs(ordered, guard_max_line_distance):
                _bump(FACET_GUARD, f"{opener}@paired:{closer}", scope)
                _bump(FACET_GUARD, f"{closer}@paired:{opener}", scope)
            for target, checker in _guard_checks(ordered, guard_max_line_distance):
                _bump(FACET_GUARD, f"{target}@checked:{checker}", scope)
    base = [
        {
            "facet": facet,
            "value": value,
            "calls": bucket.calls,
            "scopes": len(bucket.scopes),
        }
        for (facet, value), bucket in counts.items()
    ]
    combos = expand_candidates(rows, budget=candidate_budget)
    combo_dropped = int(getattr(combos, "dropped", 0))
    selected = select_facets(
        base + list(combos),
        topn=topn,
        min_gain=min_gain,
        smoothing=lift_smoothing,
    )
    select_dropped = int(getattr(selected, "dropped", 0))
    return FacetList(list(selected), dropped=combo_dropped + select_dropped)


def expand_candidates(rows: list[dict[str, Any]], *, budget: int = 500) -> FacetList:
    """Cross masked shapes with call relations per callee, capped by budget."""
    if budget <= 0:
        grouped_total = 0
        for row in rows:
            if str(row.get("callee") or ""):
                grouped_total += 1
        return FacetList([], dropped=grouped_total)
    grouped: dict[tuple[str, str, str], _Bucket] = {}
    for row in rows:
        callee = str(row.get("callee") or "")
        if not callee:
            continue
        masked = mask_call_shape(callee, row.get("args"))
        relation = str(row.get("relation") or "direct")
        key = (callee, masked, relation)
        slot = grouped.get(key)
        if slot is None:
            slot = _Bucket()
            grouped[key] = slot
        slot.calls += 1
        scope = str(row.get("scope") or "")
        if scope:
            slot.scopes.add(scope)
    ordered = sorted(grouped.items(), key=lambda kv: (-kv[1].calls, kv[0][1], kv[0][2]))
    out = []
    for (callee, masked, relation), bucket in ordered[: max(budget, 0)]:
        out.append(
            {
                "facet": FACET_COMBO,
                "value": f"{masked}@{relation}",
                "calls": bucket.calls,
                "scopes": len(bucket.scopes),
            }
        )
    return FacetList(out, dropped=max(0, len(grouped) - len(out)))


def select_facets(
    facet_rows: list[dict[str, Any]],
    *,
    topn: int = 50,
    min_gain: float = 0.0,
    smoothing: float = 0.0,
) -> FacetList:
    """Keep rows with enough contribution share, then truncate per facet."""
    totals: dict[str, int] = {}
    for row in facet_rows:
        facet = str(row.get("facet") or "")
        totals[facet] = totals.get(facet, 0) + int(row.get("calls") or 0)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in facet_rows:
        facet = str(row.get("facet") or "")
        total = totals.get(facet, 0)
        share = (
            (int(row.get("calls") or 0) + smoothing) / (total + smoothing)
            if total > 0
            else 0.0
        )
        if share < min_gain:
            continue
        grouped.setdefault(facet, []).append(row)
    out: list[dict[str, Any]] = []
    for facet in sorted(grouped):
        entries = sorted(
            grouped[facet],
            key=lambda r: (-int(r.get("calls") or 0), str(r.get("value") or "")),
        )
        out.extend(entries[: max(topn, 0)])
    return FacetList(out, dropped=max(0, len(facet_rows) - len(out)))


def score_facet_row(
    facet: str,
    value: str,
    calls: int,
    scopes: int,
    *,
    peer_rows: list[dict[str, Any]],
    total_calls: int,
    total_scopes: int,
    smoothing: float = 0.0,
) -> dict[str, Any]:
    """Read-time quality signals for one facet value: coverage and lift.

    Coverage is the scope share; lift compares the shape rate on its callee
    against the shape rate across callees. Smoothing keeps sparse shapes from
    producing extreme ratios; zero totals report a neutral lift.
    """
    coverage = (scopes / total_scopes) if total_scopes > 0 else 0.0
    concentration = 0.0
    facet_total = sum(int(r.get("calls") or 0) for r in peer_rows)
    if facet_total > 0:
        concentration = calls / facet_total
    lift = 1.0
    if facet == FACET_ARG_SHAPE and total_calls > 0:
        callee, shape = split_shape_value(value)
        callee_total = sum(
            int(r.get("calls") or 0)
            for r in peer_rows
            if facet_callee(str(r.get("value") or "")) == callee
        )
        shape_total = sum(
            int(r.get("calls") or 0)
            for r in peer_rows
            if split_shape_value(str(r.get("value") or ""))[1] == shape and shape
        )
        expected = ((callee_total + smoothing) / (total_calls + smoothing)) * (
            (shape_total + smoothing) / (total_calls + smoothing)
        )
        observed = (calls + smoothing) / (total_calls + smoothing)
        if expected > 0:
            lift = observed / expected
    return {
        "facet": facet,
        "value": value,
        "calls": calls,
        "scopes": scopes,
        "coverage": round(coverage, 4),
        "concentration": round(concentration, 4),
        "lift": round(lift, 4),
    }
