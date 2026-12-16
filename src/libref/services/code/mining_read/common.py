"""Shared profile context and table probes for mining read models."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from libref.mining import eligibility as _eligibility
from libref.services.code.usage_sources import profile_source_context

ProfileContext = tuple[list[int], set[int], dict[int, dict[str, Any]]]


def _profile_context(
    conn, version_ids: list[int], profile: str | None = None
) -> tuple[list[int], set[int], dict[int, dict[str, str]]]:
    """Resolve profile identities, sources, and audit metadata for read paths."""
    if not version_ids:
        return [], set(), {}
    name = profile or "usage"
    placeholders = ",".join("?" for _ in version_ids)
    rows = conn.execute(
        f"SELECT id, name, source_ids, fingerprint, params FROM mining_profiles"
        f" WHERE version_id IN ({placeholders}) AND name=?",
        (*version_ids, name),
    ).fetchall()
    ids = [int(r[0]) for r in rows]
    sources: set[int] = set()
    details: dict[int, dict[str, Any]] = {}
    for row in rows:
        raw = row[2]
        if not raw:
            members: list[int] = []
        else:
            try:
                values = json.loads(str(raw))
            except ValueError:
                values = []
            members = [int(v) for v in values] if isinstance(values, list) else []
        sources.update(members)
        context = profile_source_context(conn, members)
        try:
            raw_params = json.loads(str(row[4])) if row[4] else {}
        except ValueError:
            raw_params = {}
        policy = str((raw_params or {}).get("macro_policy") or "exclude")
        hint = context["hint"]
        if policy in ("review_only", "approved_only"):
            hint += (
                f"; macro policy {policy}; macro calls are visible in macro bodies,"
                " not expanded call sites"
            )
        details[int(row[0])] = {
            "name": str(row[1]),
            "fingerprint": str(row[3] or ""),
            "source_ids": members,
            "source_roles": context["roles"],
            "source_weights": context.get("weights", {}),
            "source_hint": hint,
            "macro_policy": policy,
        }
    return ids, sources, details


def _source_scope_sql(
    source_ids: list[int] | tuple[int, ...] | set[int] | None,
) -> tuple[str, list[int]]:
    """Build a source predicate; an empty profile scope matches no calls."""
    if source_ids is None:
        return "", []
    ids = sorted({int(value) for value in source_ids})
    if not ids:
        return " AND 1=0", []
    marks = ",".join("?" for _ in ids)
    return f" AND source_id IN ({marks})", ids


def is_subsequence(pattern: list[str], names: list[str]) -> bool:
    """Check whether pattern appears in order inside names."""
    pos = 0
    for want in pattern:
        while pos < len(names) and names[pos] != want:
            pos += 1
        if pos == len(names):
            return False
        pos += 1
    return True


def _parse_json_list(raw: Any) -> list:
    if not raw:
        return []
    if isinstance(raw, list):
        return list(raw)
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    return list(parsed) if isinstance(parsed, list) else []


def _call_filter_sql(
    alias: str,
    include_ambiguous: bool,
    resolve_kinds: list[str] | tuple[str, ...] | None,
    min_args: int | None,
    max_args: int | None,
    relation_kinds: list[str] | tuple[str, ...] | None = None,
    macro_policy: str = "exclude",
) -> tuple[str, list[Any]]:
    """Shared call filter with review semantics; empty inputs keep history."""
    body, params = _eligibility.admission_sql(
        alias,
        "rs",
        include_ambiguous=include_ambiguous,
        relation_kinds=relation_kinds,
        resolve_kinds=resolve_kinds,
        macro_policy=macro_policy,
        min_args=min_args,
        max_args=max_args,
    )
    if not body:
        return "", []
    return " AND " + body, params


def _sibling_filter(alias: str, review: str, include_ambiguous: bool) -> str:
    """Review and confidence filter shared by single and batched sibling reads."""
    body, _params = _eligibility.admission_sql(
        alias,
        review,
        include_ambiguous=include_ambiguous,
        macro_policy="review_only",
        target_gate=False,
    )
    return "AND " + body if body else ""


class ReadSupport:
    if TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any: ...

    def _facet_counts(self, pids: list[int]) -> dict[str, int]:
        if not pids:
            return {}
        placeholders = ",".join("?" for _ in pids)
        rows = self._conn.execute(
            "SELECT facet, count(*) FROM feature_facets"
            f" WHERE profile_id IN ({placeholders}) GROUP BY facet",
            tuple(pids),
        ).fetchall()
        return {str(facet): int(count) for facet, count in rows}
