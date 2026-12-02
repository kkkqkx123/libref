"""Shared call-instance selection for mining refreshes."""

from __future__ import annotations

from typing import Any

from libref.astminer.models import (
    TARGET_STATUS_PREFIX,
    TARGET_STATUS_RESOLVED,
    TARGET_STATUS_UNCONFIRMED,
)


def _review_map(conn, version_id: int) -> dict[int, str]:
    from libref.services.ops.review import ReviewService

    return ReviewService(conn).review_map_for_version(version_id)


def _keep_call(
    confidence: str,
    resolve_kind: str,
    status: str | None,
    include_ambiguous: bool,
    relation_kind: str = "direct",
    relation_kinds: set[str] | None = None,
    target_status: str = TARGET_STATUS_RESOLVED,
    include_unconfirmed: bool = False,
    macro_policy: str = "exclude",
) -> bool:
    if status == "conflict":
        return False
    if relation_kind == "macro":
        if macro_policy == "review_only":
            return True
        if macro_policy == "approved_only":
            return status == "approved"
        return False
    if (
        target_status == TARGET_STATUS_UNCONFIRMED
        and not include_unconfirmed
        and status != "approved"
    ):
        return False
    if target_status == TARGET_STATUS_PREFIX and not include_ambiguous:
        return status == "approved"
    if status == "approved":
        return True
    if relation_kinds and relation_kind not in relation_kinds:
        return False
    # Stdlib/builtin rows are certain externals (INFERRED), so the mining
    # exclusion rides on the source column instead of the confidence level.
    if confidence == "AMBIGUOUS" or resolve_kind in ("stdlib", "builtin"):
        return bool(include_ambiguous)
    return True


def _load_kept_calls(
    conn,
    version_id: int,
    *,
    include_ambiguous: bool = False,
    include_unconfirmed: bool = False,
    resolve_kinds: list[str] | tuple[str, ...] | None = None,
    min_args: int | None = None,
    max_args: int | None = None,
    source_ids: list[int] | tuple[int, ...] | None = None,
    relation_kinds: list[str] | tuple[str, ...] | None = None,
    macro_policy: str = "exclude",
    with_lines: bool = False,
    profile: str | None = None,
):
    """Single shared scan with review, target and source-aware filters.

    The extra line column is selected only for interval-constrained mining.
    The implementation profile additionally honors the declared target prefixes
    of its sources, so internal calls outside the target surface never enter
    target pattern candidates.
    """
    if source_ids is not None and not source_ids:
        return []
    wanted = sorted({str(k) for k in (resolve_kinds or []) if str(k).strip()})
    wanted_relations = {str(k) for k in (relation_kinds or []) if str(k).strip()}
    if macro_policy in ("review_only", "approved_only") and relation_kinds is not None:
        wanted_relations.add("macro")
    sql = (
        "SELECT callee_name, caller_file, caller, confidence, id,"
        " line_start, call_order, start_byte, resolve_kind, argument_count, sample_id,"
        " COALESCE(relation_kind,'direct'), COALESCE(target_status,'resolved_target'),"
        " args, source_id, COALESCE(source_role,'')"
        + (", line_start AS gap_line" if with_lines else "")
        + " FROM call_instances WHERE version_id=? AND in_target_api=1"
    )
    params: list[Any] = [version_id]
    if source_ids is not None:
        marks = ",".join("?" for _ in source_ids)
        sql += f" AND source_id IN ({marks})"
        params.extend(int(v) for v in source_ids)
    if wanted:
        marks = ",".join("?" for _ in wanted)
        sql += f" AND COALESCE(resolve_kind,'') IN ({marks})"
        params.extend(wanted)
    if wanted_relations:
        marks = ",".join("?" for _ in wanted_relations)
        sql += f" AND COALESCE(relation_kind,'direct') IN ({marks})"
        params.extend(sorted(wanted_relations))
    if min_args is not None:
        sql += " AND COALESCE(argument_count,0) >= ?"
        params.append(int(min_args))
    if max_args is not None:
        sql += " AND COALESCE(argument_count,0) <= ?"
        params.append(int(max_args))
    rows = conn.execute(sql, params).fetchall()
    if profile == "implementation":
        prefixes = _implementation_target_prefixes(conn, version_id, source_ids)
        if prefixes:
            rows = [row for row in rows if str(row[0]).startswith(prefixes)]
    review = _review_map(conn, version_id)
    macro_names: set[str] = set()
    if macro_policy == "exclude":
        macro_names = {
            str(row[0])
            for row in conn.execute(
                "SELECT qualified_name FROM api_entities"
                " WHERE version_id=? AND kind='macro'",
                (version_id,),
            ).fetchall()
        }
    out = []
    for r in rows:
        if macro_policy == "exclude" and str(r[0]) in macro_names:
            continue
        if _keep_call(
            str(r[3]),
            str(r[8] or ""),
            review.get(int(r[4])),
            include_ambiguous,
            str(r[11] or "direct"),
            wanted_relations,
            str(r[12] or TARGET_STATUS_RESOLVED),
            include_unconfirmed,
            macro_policy,
        ):
            out.append(tuple(r) + (int(r[16]),) if with_lines else r)
    return out


_GENERATED_MARKERS = (
    "/generated/",
    ".generated.",
    "_pb2.",
    ".min.js",
    "/dist/",
    "/build/",
)
_BAD_SNIPPET_STATUS = frozenset(
    {"unlabeled", "failed", "partial", "unsupported", "ambiguous"}
)


def _generated_path(path: str) -> bool:
    """Generated or vendored paths never enter pattern input."""
    normalized = "/" + str(path or "").replace("\\", "/")
    return any(marker in normalized for marker in _GENERATED_MARKERS)


def filter_low_quality_rows(conn, version_id: int, rows: list) -> tuple[list, int]:
    """Drop placeholder, truncated and pseudo-code snippet rows plus generated files."""
    if not rows:
        return rows, 0
    bad_samples: set[str] = set()
    try:
        records = conn.execute(
            "SELECT snippet_id, parse_status FROM doc_snippet_records"
            " WHERE version_id=?",
            (int(version_id),),
        ).fetchall()
    except Exception:  # noqa: BLE001 -- absent snippet table means no filtering
        records = []
    for snippet_id, status in records:
        if str(status or "") in _BAD_SNIPPET_STATUS:
            bad_samples.add(str(snippet_id or ""))
    if not bad_samples:
        kept = [r for r in rows if not _generated_path(str(r[1] or ""))]
        return kept, len(rows) - len(kept)
    kept = []
    for r in rows:
        if _generated_path(str(r[1] or "")):
            continue
        base = str(r[10] or "").split("::", 1)[0]
        if base and base in bad_samples:
            continue
        kept.append(r)
    return kept, len(rows) - len(kept)


def apply_source_caps(
    rows: list,
    source_ids: list[int] | tuple[int, ...] | None,
    limits_map: dict[int, dict[str, int]] | None = None,
) -> tuple[list, dict[str, int]]:
    """Enforce per-file, per-source and per-project caps in file order."""
    report = {
        "per_file_truncated": 0,
        "per_source_truncated": 0,
        "per_project_truncated": 0,
        "kept_rows": len(rows),
        "dropped_rows": 0,
    }
    if not rows:
        report["kept_rows"] = 0
        return [], report
    limits_map = dict(limits_map or {})

    def _cap(source_id: int, key: str) -> int | None:
        cap = (limits_map.get(int(source_id)) or {}).get(key)
        return int(cap) if cap else None

    ordered = sorted(
        rows,
        key=lambda r: (
            str(r[1] or ""),
            int(r[5] or 0),
            int(r[7] or 0),
            int(r[6] or 0),
            int(r[4] or 0),
        ),
    )
    per_file: dict[str, list] = {}
    for r in ordered:
        per_file.setdefault(str(r[1] or ""), []).append(r)
    staged: list = []
    for items in per_file.values():
        caps: list[int] = [
            cap
            for cap in (_cap(int(r[14] or 0), "max_per_file") for r in items if r[14])
            if cap is not None
        ]
        cap = min(caps) if caps else None
        if cap is not None and len(items) > cap:
            report["per_file_truncated"] += len(items) - cap
            staged.extend(items[:cap])
        else:
            staged.extend(items)
    by_source: dict[int, list] = {}
    for r in staged:
        by_source.setdefault(int(r[14] or 0), []).append(r)
    staged2: list = []
    for source_id, items in by_source.items():
        cap = _cap(source_id, "max_per_source")
        items = sorted(
            items,
            key=lambda r: (
                str(r[1] or ""),
                int(r[5] or 0),
                int(r[7] or 0),
                int(r[6] or 0),
                int(r[4] or 0),
            ),
        )
        if cap is not None and len(items) > cap:
            report["per_source_truncated"] += len(items) - cap
            staged2.extend(items[:cap])
        else:
            staged2.extend(items)
    project_caps = [
        int((limits_map.get(int(sid)) or {}).get("max_per_project") or 0)
        for sid in (source_ids or [])
    ]
    project_caps = [c for c in project_caps if c > 0]
    project_cap = max(project_caps) if project_caps else None
    staged2 = sorted(
        staged2,
        key=lambda r: (
            str(r[1] or ""),
            int(r[5] or 0),
            int(r[7] or 0),
            int(r[6] or 0),
            int(r[4] or 0),
        ),
    )
    if project_cap is not None and len(staged2) > project_cap:
        report["per_project_truncated"] += len(staged2) - project_cap
        staged2 = staged2[:project_cap]
    report["kept_rows"] = len(staged2)
    report["dropped_rows"] = len(rows) - len(staged2)
    return staged2, report


def _implementation_target_prefixes(
    conn, version_id: int, source_ids: list[int] | tuple[int, ...] | None
) -> tuple[str, ...]:
    """Declared target prefixes of implementation sources, empty when undeclared."""
    import json

    sql = "SELECT target_filter FROM code_sources WHERE version_id=?"
    params: list[Any] = [version_id]
    if source_ids is not None:
        marks = ",".join("?" for _ in source_ids)
        sql += f" AND id IN ({marks})"
        params.extend(int(v) for v in source_ids)
    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception:  # noqa: BLE001 — absent source metadata means no tightening
        return ()
    prefixes: set[str] = set()
    for (raw,) in rows:
        try:
            filt = json.loads(raw) if raw else {}
        except ValueError:
            continue
        for prefix in filt.get("prefixes", []) if isinstance(filt, dict) else []:
            if str(prefix).strip():
                prefixes.add(str(prefix))
    return tuple(sorted(prefixes))
