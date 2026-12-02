"""Label, tree, cluster, facet and drift reads.

High-cost views state their scan budgets explicitly. Drift compares two
profiles with a bounded full scan and truncates the output to the requested
limit. Feature summary widens the facet scan to a minimum floor so the
per-dimension top rows stay stable.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from libref.services.code.mining_read.common import (
    ProfileContext,
    _profile_context,
    _source_scope_sql,
)
from libref.services.registry.libraries import mining_version_ids

DRIFT_SCAN_LIMIT = 100000
FACET_SUMMARY_SCAN_FLOOR = 500
FACET_METRICS_SCAN_LIMIT = 100000


def _api_matches(callee: str, api: str) -> bool:
    if callee == api:
        return True
    return callee.startswith(api + ".")


class FeatureReader:
    if TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any: ...

    def _label_has_support(self) -> bool:
        try:
            if hasattr(self._conn, "table_columns"):
                cols = self._conn.table_columns("pattern_labels")
            else:
                cols = {
                    str(row[1])
                    for row in self._conn.execute(
                        "PRAGMA table_info(pattern_labels)"
                    ).fetchall()
                }
        except Exception:  # noqa: BLE001 -- optional table may be absent
            return False
        return bool(cols) and "support" in set(cols)

    def list_labels(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        containing: list[str] | None = None,
        limit: int = 50,
        profile: str | None = None,
        category: str | None = None,
        workflow: str | None = None,
        order_by_support: bool = False,
        min_support: int | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        if _ctx is not None:
            pids, _sources, profiles = _ctx
        else:
            pids, _sources, profiles = _profile_context(self._conn, vids, profile)
        if not pids:
            return []
        placeholders = ",".join("?" for _ in pids)
        if hasattr(self._conn, "table_columns") and not self._conn.table_columns(
            "pattern_labels"
        ):
            return []
        has_support = self._label_has_support()
        support_col = ", support" if has_support else ""
        order_tail = (
            " ORDER BY support DESC, updated_at DESC, pattern_hash, model, prompt_version"
            if has_support and order_by_support
            else " ORDER BY updated_at DESC, pattern_hash, model, prompt_version"
        )
        try:
            rows = self._conn.execute(
                "SELECT profile_id, pattern, pattern_hash, model, prompt_version, name,"
                f" summary, category_path, workflow, related_apis, updated_at{support_col}"
                " FROM pattern_labels"
                f" WHERE profile_id IN ({placeholders})" + order_tail,
                tuple(pids),
            ).fetchall()
        except Exception:  # noqa: BLE001 -- labels are an optional derived table
            return []
        support_idx = 11 if has_support else None
        out = []
        seen: set[str] = set()
        for row in rows:
            pid = row[0]
            raw = row[1]
            phash = row[2]
            model = row[3]
            pver = row[4]
            name = row[5]
            summary = row[6]
            cat = row[7]
            workflow_val = row[8]
            related = row[9]
            stored_support = int(row[support_idx]) if support_idx is not None else 0
            if str(phash) in seen:
                continue
            seen.add(str(phash))
            try:
                names = json.loads(raw) if raw else []
            except ValueError:
                continue
            if containing and not all(n in names for n in containing):
                continue
            try:
                cat_path = json.loads(cat) if cat else []
            except ValueError:
                cat_path = []
            try:
                rel = json.loads(related) if related else []
            except ValueError:
                rel = []
            if category is not None and str(category) not in [str(c) for c in cat_path]:
                continue
            if workflow is not None and str(workflow_val or "") != str(workflow):
                continue
            if min_support is not None and stored_support < int(min_support):
                continue
            out.append(
                {
                    "pattern": names,
                    "pattern_hash": phash,
                    "model": model,
                    "prompt_version": pver,
                    "name": name,
                    "summary": summary,
                    "category_path": cat_path,
                    "workflow": workflow_val,
                    "related_apis": rel,
                    "support": stored_support,
                    "profile": str(profiles.get(int(pid), {}).get("name") or ""),
                    "profile_fingerprint": str(
                        profiles.get(int(pid), {}).get("fingerprint") or ""
                    ),
                    "source_roles": list(
                        profiles.get(int(pid), {}).get("source_roles") or []
                    ),
                    "source_hint": str(
                        profiles.get(int(pid), {}).get("source_hint") or ""
                    ),
                    "macro_policy": str(
                        profiles.get(int(pid), {}).get("macro_policy") or "exclude"
                    ),
                }
            )
            if len(out) >= limit:
                break
        return out

    def feature_tree(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        prefix: str | None = None,
        limit: int = 100,
        profile: str | None = None,
        min_calls: int | None = None,
        min_scopes: int | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        if _ctx is not None:
            pids = _ctx[0]
        else:
            pids = _profile_context(self._conn, vids, profile)[0]
        if not pids:
            return []
        placeholders = ",".join("?" for _ in pids)
        params: list[Any] = list(pids)
        filt = ""
        if prefix:
            filt = " AND (path = ? OR path LIKE ? ESCAPE '\\')"
            params.extend(
                [
                    prefix,
                    prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    + ".%",
                ]
            )
        if min_calls is not None:
            filt += " AND calls >= ?"
            params.append(int(min_calls))
        if min_scopes is not None:
            filt += " AND scopes >= ?"
            params.append(int(min_scopes))
        params.append(limit)
        rows = self._conn.execute(
            "SELECT path, parent, depth, kind, calls, scopes FROM feature_nodes"
            f" WHERE profile_id IN ({placeholders}){filt}"
            " ORDER BY calls DESC, path LIMIT ?",
            params,
        ).fetchall()
        return [
            {
                "path": r[0],
                "parent": r[1],
                "depth": r[2],
                "kind": r[3],
                "calls": r[4],
                "scopes": r[5],
            }
            for r in rows
        ]

    def api_clusters(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        containing: list[str] | None = None,
        limit: int = 50,
        profile: str | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        pids = (_ctx or _profile_context(self._conn, vids, profile))[0]
        if not pids:
            return []
        placeholders = ",".join("?" for _ in pids)
        rows = self._conn.execute(
            "SELECT cluster_id, member, size, representative FROM api_clusters"
            f" WHERE profile_id IN ({placeholders})"
            " ORDER BY cluster_id, member",
            tuple(pids),
        ).fetchall()
        grouped: dict[int, dict[str, Any]] = {}
        order: list[int] = []
        for cid, member, size, rep in rows:
            slot = grouped.get(int(cid))
            if slot is None:
                slot = {
                    "cluster_id": int(cid),
                    "members": [],
                    "size": int(size),
                    "representative": rep,
                }
                grouped[int(cid)] = slot
                order.append(int(cid))
            slot["members"].append(member)
        out = [grouped[cid] for cid in order]
        if containing:
            out = [g for g in out if all(n in g["members"] for n in containing)]
        return out[:limit]

    def _load_facet_rows(
        self, pids: list[int], facet: str | None = None
    ) -> list[dict[str, Any]]:
        if not pids or not self._table_present("feature_facets"):
            return []
        placeholders = ",".join("?" for _ in pids)
        params: list[Any] = list(pids)
        filt = ""
        if facet:
            filt += " AND facet=?"
            params.append(facet)
        rows = self._conn.execute(
            "SELECT facet, value, calls, scopes FROM feature_facets"
            f" WHERE profile_id IN ({placeholders}){filt}"
            " ORDER BY calls DESC, value",
            params,
        ).fetchall()
        return [
            {"facet": r[0], "value": r[1], "calls": r[2], "scopes": r[3]} for r in rows
        ]

    def list_facets(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        facet: str | None = None,
        containing: list[str] | None = None,
        api: str | None = None,
        limit: int = 50,
        profile: str | None = None,
        min_calls: int | None = None,
        min_scopes: int | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        pids = (_ctx or _profile_context(self._conn, vids, profile))[0]
        if not pids:
            return []
        rows = self._load_facet_rows(pids, facet)
        out = rows
        if api:
            from libref.mining.facets import facet_callee

            out = [
                r
                for r in out
                if _api_matches(str(facet_callee(str(r["value"]))), str(api))
            ]
        if containing:
            out = [r for r in out if all(n in str(r["value"]) for n in containing)]
        if min_calls is not None:
            out = [r for r in out if int(r["calls"]) >= int(min_calls)]
        if min_scopes is not None:
            out = [r for r in out if int(r["scopes"]) >= int(min_scopes)]
        return out[:limit]

    def facet_summary(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        limit: int = 50,
        profile: str | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        ctx = _ctx or _profile_context(self._conn, vids, profile)
        pids = ctx[0]
        rows = self._load_facet_rows(pids, None)
        rows = rows[: max(int(limit), FACET_SUMMARY_SCAN_FLOOR)]
        by_facet: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_facet.setdefault(str(row["facet"]), []).append(row)
        summary = {
            facet: {
                "rows": len(values),
                "calls": sum(int(v["calls"]) for v in values),
                "top": values[:10],
            }
            for facet, values in sorted(by_facet.items())
        }
        health = self.mining_health(
            library,
            version,
            ecosystem,
            tenant_id=tenant_id,
            profile=profile,
            _ctx=ctx,
        )
        return [
            {
                "facets": summary,
                "patterns": health.get("patterns", 0),
                "total_support": health.get("total_support", 0),
                "reusability": health.get("reusability", 0.0),
                "diversity": health.get("diversity", 0.0),
            }
        ]

    def facet_metrics(
        self,
        facet: str,
        value: str,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        profile: str | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> dict[str, Any]:
        from libref.config import setting_or_default
        from libref.mining.facets import score_facet_row

        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        ctx = _ctx or _profile_context(self._conn, vids, profile)
        rows = self._load_facet_rows(ctx[0], facet)
        rows = rows[:FACET_METRICS_SCAN_LIMIT]
        target = next((r for r in rows if str(r["value"]) == value), None)
        if target is None:
            raise ValueError(f"unknown facet value: {facet}={value}")
        _pids, sources, _profiles = ctx
        total_calls = self._count_profile_calls(vids, sources)
        total_scopes = self._count_profile_scopes(vids, sources)
        return score_facet_row(
            facet,
            value,
            int(target["calls"]),
            int(target["scopes"]),
            peer_rows=rows,
            total_calls=total_calls,
            total_scopes=total_scopes,
            smoothing=float(setting_or_default(self._settings, "facet_lift_smoothing")),
        )

    def list_cluster_labels(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        containing: list[str] | None = None,
        limit: int = 50,
        profile: str | None = None,
        *,
        _ctx: ProfileContext | None = None,
    ) -> list[dict[str, Any]]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return []
        if _ctx is not None:
            pids, _sources, profiles = _ctx
        else:
            pids, _sources, profiles = _profile_context(self._conn, vids, profile)
        if not pids:
            return []
        if not self._table_present("cluster_labels"):
            return []
        placeholders = ",".join("?" for _ in pids)
        rows = self._conn.execute(
            "SELECT profile_id, cluster_key, members, model, prompt_version, name,"
            " summary, category_path, workflow, related_apis, source_note, updated_at"
            " FROM cluster_labels"
            f" WHERE profile_id IN ({placeholders})"
            " ORDER BY updated_at DESC, cluster_key, model, prompt_version",
            tuple(pids),
        ).fetchall()
        out = []
        seen: set[str] = set()
        for (
            pid,
            key,
            raw,
            model,
            pver,
            name,
            summary,
            cat,
            workflow,
            related,
            note,
            _updated,
        ) in rows:
            if str(key) in seen:
                continue
            seen.add(str(key))
            try:
                members = json.loads(raw) if raw else []
            except ValueError:
                continue
            if containing and not all(n in members for n in containing):
                continue
            try:
                cat_path = json.loads(cat) if cat else []
            except ValueError:
                cat_path = []
            try:
                rel = json.loads(related) if related else []
            except ValueError:
                rel = []
            out.append(
                {
                    "cluster_key": key,
                    "members": members,
                    "model": model,
                    "prompt_version": pver,
                    "name": name,
                    "summary": summary,
                    "category_path": cat_path,
                    "workflow": workflow,
                    "related_apis": rel,
                    "source_note": note,
                    "profile": str(profiles.get(int(pid), {}).get("name") or ""),
                }
            )
            if len(out) >= limit:
                break
        return out

    def profile_drift(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        profile: str | None = None,
        compare_profile: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Set-difference and support drift between two profiles.

        Both profiles are scanned in full up to the scan budget, then the
        merged differences are truncated to the requested limit.
        """
        from libref.config import setting_or_default

        if not compare_profile:
            raise ValueError(
                "drift view requires compare_profile; "
                "resolve the exact qualified name via document retrieval first, "
                "mining reads are exact-only and do not accept short names or natural language"
            )
        cap = (
            int(limit)
            if limit is not None
            else int(setting_or_default(self._settings, "drift_topn"))
        )
        before = {
            json.dumps(p["pattern"], ensure_ascii=False): int(p["support"])
            for p in self.list_patterns(
                library,
                version,
                ecosystem,
                limit=DRIFT_SCAN_LIMIT,
                tenant_id=tenant_id,
                profile=profile,
            )
        }
        after = {
            json.dumps(p["pattern"], ensure_ascii=False): int(p["support"])
            for p in self.list_patterns(
                library,
                version,
                ecosystem,
                limit=DRIFT_SCAN_LIMIT,
                tenant_id=tenant_id,
                profile=compare_profile,
            )
        }
        changes: list[dict[str, Any]] = []
        for payload in sorted(set(after) - set(before)):
            changes.append(
                {
                    "kind": "pattern_added",
                    "pattern": json.loads(payload),
                    "support_before": 0,
                    "support_after": after[payload],
                    "delta": after[payload],
                }
            )
        for payload in sorted(set(before) - set(after)):
            changes.append(
                {
                    "kind": "pattern_removed",
                    "pattern": json.loads(payload),
                    "support_before": before[payload],
                    "support_after": 0,
                    "delta": -before[payload],
                }
            )
        for payload in sorted(set(before) & set(after)):
            delta = after[payload] - before[payload]
            if delta:
                changes.append(
                    {
                        "kind": "pattern_changed",
                        "pattern": json.loads(payload),
                        "support_before": before[payload],
                        "support_after": after[payload],
                        "delta": delta,
                    }
                )
        before_facets = {
            (str(r["facet"]), str(r["value"])): (int(r["calls"]), int(r["scopes"]))
            for r in self.list_facets(
                library,
                version,
                ecosystem,
                tenant_id,
                limit=DRIFT_SCAN_LIMIT,
                profile=profile,
            )
        }
        after_facets = {
            (str(r["facet"]), str(r["value"])): (int(r["calls"]), int(r["scopes"]))
            for r in self.list_facets(
                library,
                version,
                ecosystem,
                tenant_id,
                limit=DRIFT_SCAN_LIMIT,
                profile=compare_profile,
            )
        }
        for key in sorted(set(after_facets) - set(before_facets)):
            calls, _scopes = after_facets[key]
            changes.append(
                {
                    "kind": "facet_added",
                    "facet": key[0],
                    "value": key[1],
                    "calls_before": 0,
                    "calls_after": calls,
                    "delta": calls,
                }
            )
        for key in sorted(set(before_facets) - set(after_facets)):
            calls, _scopes = before_facets[key]
            changes.append(
                {
                    "kind": "facet_removed",
                    "facet": key[0],
                    "value": key[1],
                    "calls_before": calls,
                    "calls_after": 0,
                    "delta": -calls,
                }
            )
        for key in sorted(set(before_facets) & set(after_facets)):
            delta = after_facets[key][0] - before_facets[key][0]
            if delta:
                changes.append(
                    {
                        "kind": "facet_changed",
                        "facet": key[0],
                        "value": key[1],
                        "calls_before": before_facets[key][0],
                        "calls_after": after_facets[key][0],
                        "delta": delta,
                    }
                )
        changes.sort(key=lambda c: (-abs(int(c["delta"])), str(c["kind"])))
        return changes[:cap]

    def _count_profile_calls(self, vids: list[int], sources: set[int]) -> int:
        if not vids:
            return 0
        filt, params = _source_scope_sql(sources if sources else None)
        try:
            row = self._conn.execute(
                "SELECT count(*) FROM call_instances WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND in_target_api=1{filt}",
                (*vids, *params),
            ).fetchone()
        except Exception:  # noqa: BLE001 -- health must not fail on odd backends
            return 0
        return int(row[0]) if row else 0

    def _count_profile_scopes(self, vids: list[int], sources: set[int]) -> int:
        if not vids:
            return 0
        filt, params = _source_scope_sql(sources if sources else None)
        scope_expr = "call_instances.scope"
        try:
            row = self._conn.execute(
                f"SELECT count(DISTINCT {scope_expr}) FROM call_instances"
                " WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND in_target_api=1{filt}",
                (*vids, *params),
            ).fetchone()
        except Exception:  # noqa: BLE001 -- health must not fail on odd backends
            return 0
        return int(row[0]) if row else 0
