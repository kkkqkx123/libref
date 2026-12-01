"""API frequency, argument shape and co-occurrence reads."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from libref.services.code.mining_read.common import (
    _call_filter_sql,
    _profile_context,
    _sibling_filter,
    _source_scope_sql,
)
from libref.services.registry.libraries import mining_version_ids


def _alias_source(alias, sources):
    ids = sorted({int(v) for v in sources})
    if not ids:
        return " AND 1=0", []
    marks = ",".join("?" for _ in ids)
    return f" AND {alias}.source_id IN ({marks})", ids


def _alias_extra(
    alias,
    resolve_kinds,
    min_args,
    max_args,
    relation_kinds,
    macro_policy,
    review_alias="rs",
):
    parts: list[str] = []
    params: list[Any] = []
    wanted = sorted({str(k) for k in (resolve_kinds or []) if str(k).strip()})
    if wanted:
        marks = ",".join("?" for _ in wanted)
        parts.append(f" AND {alias}.resolve_kind IN ({marks})")
        params.extend(wanted)
    relations = sorted({str(k) for k in (relation_kinds or []) if str(k).strip()})
    policy = str(macro_policy or "exclude")
    if policy == "exclude" and "macro" in relations:
        policy = "review_only"
    if relations:
        marks = ",".join("?" for _ in relations)
        parts.append(f" AND COALESCE({alias}.relation_kind,'direct') IN ({marks})")
        params.extend(relations)
    elif policy == "approved_only":
        parts.append(
            f" AND (COALESCE({alias}.relation_kind,'direct') != 'macro'"
            f" OR {review_alias}.status='approved')"
        )
    elif policy != "review_only":
        parts.append(f" AND COALESCE({alias}.relation_kind,'direct') != 'macro'")
    if min_args is not None:
        parts.append(f" AND {alias}.argument_count >= ?")
        params.append(int(min_args))
    if max_args is not None:
        parts.append(f" AND {alias}.argument_count <= ?")
        params.append(int(max_args))
    return "".join(parts), params


class ApiUsageReader:
    if TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any: ...

    def api_usage_counts(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int | None = None,
        include_ambiguous: bool = False,
        apis: list[str] | tuple[str, ...] | set[str] | None = None,
        profile: str | None = None,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        _pids, sources, profiles = _profile_context(self._conn, vids, profile)
        if not _pids:
            return []
        policy = next(iter(profiles.values()), {}).get("macro_policy", "exclude")
        wanted = sorted({str(a) for a in (apis or []) if str(a).strip()})
        placeholders = ",".join("?" for _ in vids)
        extra, extra_params = _call_filter_sql(
            "call_instances",
            include_ambiguous,
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            macro_policy=str(policy),
        )
        source_filt, source_params = _source_scope_sql(sources)
        sql = (
            "SELECT callee_name, count(*), "
            f"count(DISTINCT call_instances.scope) "
            "FROM call_instances LEFT JOIN review_status rs "
            "ON rs.entity_type='call_instance' AND rs.entity_id=call_instances.id "
            f"WHERE version_id IN ({placeholders}) AND call_instances.in_target_api=1"
            f"{source_filt}{extra} "
            "GROUP BY callee_name ORDER BY count(*) DESC, callee_name"
        )
        params: list[Any] = [*vids, *source_params, *extra_params]
        rows = self._conn.execute(sql, params).fetchall()
        out = [{"api": r[0], "calls": r[1], "scopes": r[2]} for r in rows]
        if wanted:
            keep = set(wanted)
            out = [r for r in out if str(r["api"]) in keep]
        if limit is not None:
            out = out[: max(0, int(limit))]
        return out

    def arg_shapes(
        self,
        api: str,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 10,
        include_ambiguous: bool = False,
        profile: str | None = None,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        _pids, sources, profiles = _profile_context(self._conn, vids, profile)
        if not _pids:
            return []
        policy = next(iter(profiles.values()), {}).get("macro_policy", "exclude")
        placeholders = ",".join("?" for _ in vids)
        extra, extra_params = _call_filter_sql(
            "call_instances",
            include_ambiguous,
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            macro_policy=str(policy),
        )
        source_filt, source_params = _source_scope_sql(sources)
        rows = self._conn.execute(
            "SELECT args, count(*) FROM call_instances LEFT JOIN review_status rs "
            "ON rs.entity_type='call_instance' AND rs.entity_id=call_instances.id "
            f"WHERE version_id IN ({placeholders}) AND callee_name = ? "
            f"AND call_instances.in_target_api=1{source_filt}{extra} "
            "GROUP BY args ORDER BY count(*) DESC LIMIT ?",
            (*vids, api, *source_params, *extra_params, limit),
        ).fetchall()
        out = []
        for raw, count in rows:
            try:
                parsed = json.loads(raw) if raw else []
            except ValueError:
                parsed = [raw]
            out.append({"args": parsed, "count": count})
        return out

    def related_apis(
        self,
        api: str,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 10,
        include_ambiguous: bool = False,
        profile: str | None = None,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        from libref.services.code.mining_read.common import _profile_context

        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        _pids, sources, profiles = _profile_context(self._conn, vids, profile)
        if not _pids:
            return []
        policy = next(iter(profiles.values()), {}).get("macro_policy", "exclude")
        placeholders = ",".join("?" for _ in vids)
        conf = _sibling_filter("c", "rc", include_ambiguous)
        tconf = _sibling_filter("call_instances", "rt", include_ambiguous)
        scope_ids = sorted({int(v) for v in sources})
        source_marks = ",".join("?" for _ in scope_ids)
        source_t = (
            f" AND call_instances.source_id IN ({source_marks})"
            if scope_ids
            else " AND 1=0"
        )
        source_c = f" AND c.source_id IN ({source_marks})" if scope_ids else " AND 1=0"
        target_extra_t = " AND call_instances.in_target_api=1"
        target_extra_c = " AND c.in_target_api=1"
        extra_t, params_t = _alias_extra(
            "call_instances",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            policy,
            review_alias="rt",
        )
        extra_c, params_c = _alias_extra(
            "c",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            policy,
            review_alias="rc",
        )
        rows = self._conn.execute(
            "WITH target(s) AS ("
            f" SELECT DISTINCT call_instances.scope"
            " FROM call_instances LEFT JOIN review_status rt "
            "ON rt.entity_type='call_instance' AND rt.entity_id=call_instances.id"
            f" WHERE version_id IN ({placeholders}) AND callee_name = ?{source_t}{target_extra_t}{extra_t} {tconf})"
            " SELECT c.callee_name,"
            f" count(DISTINCT c.scope),"
            " count(*) FROM call_instances c LEFT JOIN review_status rc "
            "ON rc.entity_type='call_instance' AND rc.entity_id=c.id"
            f" JOIN target t ON c.scope = t.s"
            f" WHERE c.version_id IN ({placeholders}) AND c.callee_name != ?{source_c}{target_extra_c}{extra_c} {conf}"
            " GROUP BY c.callee_name"
            " ORDER BY 2 DESC, 3 DESC, c.callee_name LIMIT ?",
            (
                *vids,
                api,
                *scope_ids,
                *params_t,
                *vids,
                api,
                *scope_ids,
                *params_c,
                limit,
            ),
        ).fetchall()
        return [{"api": r[0], "scopes": r[1], "calls": r[2]} for r in rows]

    def related_apis_batch(
        self,
        apis: list[str] | tuple[str, ...] | set[str],
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 4,
        include_ambiguous: bool = False,
        profile: str | None = None,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Sibling APIs for every requested API in one grouped query."""
        wanted = sorted({str(api) for api in apis if api})
        if not wanted:
            return {}
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return {api: [] for api in wanted}
        _pids, sources, profiles = _profile_context(self._conn, vids, profile)
        if not _pids:
            return {api: [] for api in wanted}
        policy = next(iter(profiles.values()), {}).get("macro_policy", "exclude")
        placeholders = ",".join("?" for _ in vids)
        marks = ",".join("?" for _ in wanted)
        conf = _sibling_filter("c", "rc", include_ambiguous)
        tconf = _sibling_filter("call_instances", "rt", include_ambiguous)
        source_t, params_t0 = _alias_source("call_instances", sources)
        source_c, params_c0 = _alias_source("c", sources)
        extra_t, params_t1 = _alias_extra(
            "call_instances",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            str(policy),
            review_alias="rt",
        )
        extra_c, params_c1 = _alias_extra(
            "c",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            str(policy),
            review_alias="rc",
        )
        rows = self._conn.execute(
            "WITH target(api, s) AS ("
            f" SELECT DISTINCT call_instances.callee_name, call_instances.scope"
            " FROM call_instances LEFT JOIN review_status rt "
            "ON rt.entity_type='call_instance' AND rt.entity_id=call_instances.id"
            f" WHERE version_id IN ({placeholders}) AND callee_name IN ({marks}){source_t}{extra_t} AND call_instances.in_target_api=1 {tconf})"
            " SELECT t.api, c.callee_name, count(DISTINCT c.scope), count(*)"
            " FROM call_instances c LEFT JOIN review_status rc "
            "ON rc.entity_type='call_instance' AND rc.entity_id=c.id"
            " JOIN target t ON c.scope = t.s"
            f" WHERE c.version_id IN ({placeholders}){source_c}{extra_c} AND c.in_target_api=1 {conf}"
            " GROUP BY t.api, c.callee_name"
            " ORDER BY t.api, 3 DESC, 4 DESC, c.callee_name",
            (*vids, *wanted, *params_t0, *params_t1, *vids, *params_c0, *params_c1),
        ).fetchall()
        out: dict[str, list[dict[str, Any]]] = {api: [] for api in wanted}
        for api, sibling, scopes, calls in rows:
            api, sibling = str(api), str(sibling)
            if api == sibling or len(out[api]) >= limit:
                continue
            out[api].append({"api": sibling, "scopes": scopes, "calls": calls})
        return out

    def related_common(
        self,
        apis: list[str],
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 10,
        include_ambiguous: bool = False,
        profile: str | None = None,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        if not apis:
            return []
        wanted = sorted({a for a in apis if a})
        if not wanted:
            return []
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        _pids, sources, profiles = _profile_context(self._conn, vids, profile)
        if not _pids:
            return []
        _policy = next(iter(profiles.values()), {}).get("macro_policy", "exclude")
        _scope_ids = sorted({int(v) for v in sources})
        _marks = ",".join("?" for _ in _scope_ids)
        _src_h = f" AND h.source_id IN ({_marks})" if _scope_ids else " AND 1=0"
        _src_h2 = f" AND h2.source_id IN ({_marks})" if _scope_ids else " AND 1=0"
        _src_tot = (
            f" AND call_instances.source_id IN ({_marks})" if _scope_ids else " AND 1=0"
        )
        _extra_h, _params_h = _alias_extra(
            "h",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            str(_policy),
            review_alias="rh",
        )
        _extra_h2, _params_h2 = _alias_extra(
            "h2",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            str(_policy),
            review_alias="rh2",
        )
        _extra_tot, _params_tot = _alias_extra(
            "call_instances",
            resolve_kinds,
            min_args,
            max_args,
            relation_kinds,
            str(_policy),
        )
        placeholders = ",".join("?" for _ in vids)
        base_filter = "(rs.status IS NULL OR rs.status != 'conflict')"
        if include_ambiguous:
            conf = f"AND {base_filter}"
        else:
            conf = (
                f"AND {base_filter} "
                "AND (call_instances.confidence != 'AMBIGUOUS'"
                " OR rs.status='approved')"
                " AND (COALESCE(call_instances.resolve_kind,'') NOT IN ('stdlib','builtin')"
                " OR rs.status='approved')"
            )
        placeholders_w = ",".join("?" for _ in wanted)
        no_conflict_inner = "(rh2.status IS NULL OR rh2.status != 'conflict')"
        no_conflict_outer = "(rh.status IS NULL OR rh.status != 'conflict')"
        if include_ambiguous:
            inner_conf = f"AND {no_conflict_inner}"
            outer_conf = f"AND {no_conflict_outer}"
        else:
            inner_conf = (
                f"AND {no_conflict_inner} "
                "AND (h2.confidence != 'AMBIGUOUS' OR rh2.status='approved')"
                " AND (h2.resolve_kind NOT IN ('stdlib','builtin')"
                " OR rh2.status='approved')"
            )
            outer_conf = (
                f"AND {no_conflict_outer} "
                "AND (h.confidence != 'AMBIGUOUS' OR rh.status='approved')"
                " AND (COALESCE(h.resolve_kind,'') NOT IN ('stdlib','builtin')"
                " OR rh.status='approved')"
            )
        hit_rows = self._conn.execute(
            f"SELECT h.scope, h.callee_name"
            " FROM call_instances h LEFT JOIN review_status rh"
            " ON rh.entity_type='call_instance' AND rh.entity_id=h.id"
            f" JOIN (SELECT h2.scope AS hk"
            " FROM call_instances h2 LEFT JOIN review_status rh2"
            " ON rh2.entity_type='call_instance' AND rh2.entity_id=h2.id"
            f" WHERE h2.version_id IN ({placeholders}) AND h2.callee_name IN ({placeholders_w}) AND h2.in_target_api=1{_src_h2}{_extra_h2} {inner_conf}"
            " GROUP BY hk"
            f" HAVING COUNT(DISTINCT h2.callee_name) = {len(wanted)})"
            f" ON h.scope = hk"
            f" WHERE h.version_id IN ({placeholders}) AND h.in_target_api=1{_src_h}{_extra_h} {outer_conf}",
            (*vids, *wanted, *_scope_ids, *_params_h2, *vids, *_scope_ids, *_params_h),
        ).fetchall()
        if not hit_rows:
            return []
        scopes: dict[str, set[str]] = {}
        for scope, callee in hit_rows:
            scopes.setdefault(str(scope), set()).add(str(callee))
        wanted_set = set(wanted)
        counter: dict[str, dict[str, int]] = {}
        for have in scopes.values():
            for name in have:
                if name in wanted_set:
                    continue
                slot = counter.setdefault(name, {"scopes": 0, "calls": 0})
                slot["scopes"] += 1
        rows = self._conn.execute(
            "SELECT callee_name, count(*) FROM call_instances"
            " LEFT JOIN review_status rs ON rs.entity_type='call_instance'"
            " AND rs.entity_id=call_instances.id"
            f" WHERE version_id IN ({placeholders}) AND call_instances.in_target_api=1{_src_tot}{_extra_tot} {conf}"
            " GROUP BY callee_name",
            (*vids, *_scope_ids, *_params_tot),
        ).fetchall()
        totals = {str(r[0]): int(r[1]) for r in rows}
        ranked = sorted(
            counter.items(),
            key=lambda kv: (-kv[1]["scopes"], -totals.get(kv[0], 0), kv[0]),
        )
        return [
            {"api": name, "scopes": info["scopes"], "calls": totals.get(name, 0)}
            for name, info in ranked[:limit]
        ]

    def _arg_shapes_with_facets(
        self,
        api: str,
        *,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 10,
        profile: str | None = None,
        include_ambiguous: bool = False,
        resolve_kinds: list[str] | tuple[str, ...] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        relation_kinds: list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        from libref.mining.facets import mask_call_shape

        rows = self.arg_shapes(
            api,
            library=library,
            version=version,
            ecosystem=ecosystem,
            limit=limit,
            tenant_id=tenant_id,
            include_ambiguous=include_ambiguous,
            profile=profile,
            resolve_kinds=resolve_kinds,
            min_args=min_args,
            max_args=max_args,
            relation_kinds=relation_kinds,
        )
        known = self._facet_weights_for_api(
            api, library, version, ecosystem, tenant_id=tenant_id, profile=profile
        )
        for row in rows:
            value = mask_call_shape(api, row.get("args"))
            match = known.get(value)
            row["facet"] = value
            row["facet_calls"] = int(match[0]) if match else 0
            row["facet_scopes"] = int(match[1]) if match else 0
        return rows

    def _facet_weights_for_api(
        self,
        api: str,
        library: str | None,
        version: str | None,
        ecosystem: str | None,
        tenant_id: str | None = None,
        profile: str | None = None,
    ) -> dict[str, tuple[int, int]]:
        """Profile-scoped arg-shape facet rows for one API, like arg_shapes."""
        from libref.mining.facets import FACET_ARG_SHAPE

        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids or not self._table_present("feature_facets"):
            return {}
        pids, _sources, _profiles = _profile_context(self._conn, vids, profile)
        if not pids:
            return {}
        placeholders = ",".join("?" for _ in pids)
        try:
            rows = self._conn.execute(
                "SELECT value, max(calls), max(scopes) FROM feature_facets"
                f" WHERE profile_id IN ({placeholders}) AND facet=?"
                " AND (value=? OR value LIKE ? ESCAPE '\\')"
                " GROUP BY value",
                (*pids, FACET_ARG_SHAPE, f"{api}(", f"{api}(%"),
            ).fetchall()
        except Exception:  # noqa: BLE001 -- facet tags are advisory
            return {}
        return {str(value): (int(calls), int(scopes)) for value, calls, scopes in rows}
