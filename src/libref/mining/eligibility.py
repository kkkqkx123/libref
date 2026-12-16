"""Single admission predicate for call instances used by mining and graph reads.

One parameter set drives both the in-memory predicate and the generated SQL
fragment so every consumer admits the same rows. Approval overrides the
confidence and target-status exclusions only; it never overrides an explicit
relation or resolve whitelist, and the macro policy gate runs before the
approval shortcut except under the approved-only policy that it defines.
"""

from __future__ import annotations

from typing import Any

EXCLUDED_RESOLVE_KINDS = ("stdlib", "builtin")

MACRO_POLICIES = ("exclude", "review_only", "approved_only")


def _clean(values) -> tuple[str, ...]:
    return tuple(sorted({str(v) for v in (values or ()) if str(v).strip()}))


def keep(
    confidence: str,
    resolve_kind: str,
    relation_kind: str,
    target_status: str,
    review_status: str | None,
    *,
    include_ambiguous: bool = False,
    include_unconfirmed: bool = False,
    relation_kinds=None,
    resolve_kinds=None,
    macro_policy: str = "exclude",
) -> bool:
    """Decide whether one call row is admitted under the given policy."""
    if review_status == "conflict":
        return False
    relations = _clean(relation_kinds)
    if relations and relation_kind not in relations:
        return False
    resolves = _clean(resolve_kinds)
    if resolves and resolve_kind not in resolves:
        return False
    if relation_kind == "macro":
        effective = str(macro_policy or "exclude")
        if effective == "exclude" and "macro" in relations:
            # An explicit whitelist naming macro is a deliberate request to
            # see macro rows; treat it as the review-only gate.
            effective = "review_only"
        if effective == "approved_only":
            return review_status == "approved"
        if effective != "review_only":
            return False
    if review_status == "approved":
        return True
    if target_status == "version_unconfirmed" and not include_unconfirmed:
        return False
    if target_status == "prefix_candidate" and not include_ambiguous:
        return False
    if include_ambiguous:
        return True
    return not (confidence == "AMBIGUOUS" or resolve_kind in EXCLUDED_RESOLVE_KINDS)


def whitelist_sql(
    alias: str,
    review_alias: str,
    *,
    relation_kinds=None,
    resolve_kinds=None,
    macro_policy: str = "exclude",
    min_args: int | None = None,
    max_args: int | None = None,
) -> tuple[str, list[Any]]:
    """Explicit whitelist, macro gate and argument-count conditions only."""
    prefix = f"{alias}." if alias else ""
    parts: list[str] = []
    params: list[Any] = []
    resolves = _clean(resolve_kinds)
    if resolves:
        marks = ",".join("?" for _ in resolves)
        parts.append(f"{prefix}resolve_kind IN ({marks})")
        params.extend(resolves)
    relations = _clean(relation_kinds)
    policy = str(macro_policy or "exclude")
    if policy == "exclude" and "macro" in relations:
        policy = "review_only"
    if relations:
        marks = ",".join("?" for _ in relations)
        parts.append(f"COALESCE({prefix}relation_kind,'direct') IN ({marks})")
        params.extend(relations)
    if policy == "approved_only":
        parts.append(
            f"(COALESCE({prefix}relation_kind,'direct') != 'macro'"
            f" OR {review_alias}.status='approved')"
        )
    elif policy != "review_only":
        parts.append(f"COALESCE({prefix}relation_kind,'direct') != 'macro'")
    if min_args is not None:
        parts.append(f"{prefix}argument_count >= ?")
        params.append(int(min_args))
    if max_args is not None:
        parts.append(f"{prefix}argument_count <= ?")
        params.append(int(max_args))
    return " AND ".join(parts), params


def admission_sql(
    alias: str,
    review_alias: str,
    *,
    include_ambiguous: bool = False,
    include_unconfirmed: bool = False,
    relation_kinds=None,
    resolve_kinds=None,
    macro_policy: str = "exclude",
    min_args: int | None = None,
    max_args: int | None = None,
    target_gate: bool = True,
) -> tuple[str, list[Any]]:
    """Full admission conditions; the leading separator is left to the caller.

    With ``target_gate`` disabled the target-status clauses are omitted and
    only conflict, whitelist, macro, confidence and argument conditions are
    emitted, matching the sibling-read paths that select no target column.
    """
    prefix = f"{alias}." if alias else ""
    parts: list[str] = [
        f"({review_alias}.status IS NULL OR {review_alias}.status != 'conflict')"
    ]
    params: list[Any] = []
    white, white_params = whitelist_sql(
        alias,
        review_alias,
        relation_kinds=relation_kinds,
        resolve_kinds=resolve_kinds,
        macro_policy=macro_policy,
        min_args=min_args,
        max_args=max_args,
    )
    if white:
        parts.append(white)
        params.extend(white_params)
    if target_gate:
        if not include_unconfirmed:
            parts.append(
                f"(COALESCE({prefix}target_status,'resolved_target')"
                " != 'version_unconfirmed' OR"
                f" {review_alias}.status='approved')"
            )
        if not include_ambiguous:
            parts.append(
                f"(COALESCE({prefix}target_status,'resolved_target')"
                " != 'prefix_candidate' OR"
                f" {review_alias}.status='approved')"
            )
    if not include_ambiguous:
        parts.append(
            f"({prefix}confidence != 'AMBIGUOUS' OR {review_alias}.status='approved')"
        )
        # Constant names are inlined so callers that discard the returned
        # parameters (sibling reads) cannot drift from the predicate.
        marks = ",".join(f"'{name}'" for name in EXCLUDED_RESOLVE_KINDS)
        parts.append(
            f"(COALESCE({prefix}resolve_kind,'') NOT IN ({marks})"
            f" OR {review_alias}.status='approved')"
        )
    return " AND ".join(parts), params
