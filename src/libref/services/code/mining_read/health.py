"""Mining distribution, quality and health reads."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from libref.astminer.models import (
    CALL_ROLES,
    RELATION_KINDS,
    RESOLVE_KINDS,
    TARGET_STATUS_PREFIX,
)
from libref.config import setting_or_default as _setting
from libref.limits import INSIGHT_ROWS
from libref.services.code.mining_read.common import (
    ProfileContext,
    _parse_json_list,
    _profile_context,
    _source_scope_sql,
)
from libref.services.registry.libraries import mining_version_ids

_PARSE_CATEGORIES = (
    "parsed",
    "placeholder",
    "truncated",
    "mixed_unparseable",
)
_PARSE_STATUS_CATEGORY = {
    "ok": "parsed",
    "unlabeled": "placeholder",
    "failed": "placeholder",
    "partial": "truncated",
    "unsupported": "mixed_unparseable",
    "ambiguous": "mixed_unparseable",
}


def probe_registry_diff(
    candidates: set[str] | list[str] | tuple[str, ...],
    registered: set[str] | list[str] | tuple[str, ...],
) -> dict[str, list[str]]:
    """Pure set difference between probed candidates and registered sources."""
    wanted = {str(item) for item in candidates if str(item)}
    stored = {str(item) for item in registered if str(item)}
    return {
        "missing": sorted(stored - wanted),
        "extra": sorted(wanted - stored),
    }


def _ratio(part: int, total: int) -> float | None:
    return round(part / total, 4) if total else None


def parse_rate_rows(rows: list[tuple[str, str, int]]) -> dict[str, dict[str, Any]]:
    """Four-way parse outcome shares per source, summing to one when data exists."""
    grouped: dict[str, dict[str, int]] = {}
    for source, status, count in rows:
        category = _PARSE_STATUS_CATEGORY.get(str(status), "placeholder")
        slot = grouped.setdefault(
            str(source), {category: 0 for category in _PARSE_CATEGORIES}
        )
        slot[category] += int(count)
    out: dict[str, dict[str, Any]] = {}
    for source in sorted(grouped):
        counts = grouped[source]
        total = sum(counts.values())
        out[source] = {
            **{key: _ratio(counts[key], total) for key in _PARSE_CATEGORIES},
            "total": total,
        }
    return out


class HealthReader:
    if TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any: ...

    def mining_health(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        profile: str | None = None,
        *,
        probe_candidates: set[str] | list[str] | tuple[str, ...] | None = None,
        _ctx: ProfileContext | None = None,
    ) -> dict[str, Any]:
        from libref.mining.idiom import reuse_diversity

        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        ctx = _ctx or _profile_context(self._conn, vids, profile)
        pids, sources, _profiles = ctx
        patterns, pattern_total = self._sample_patterns(pids, INSIGHT_ROWS)
        clusters, cluster_total = self._sample_clusters(pids, INSIGHT_ROWS)
        health = reuse_diversity(patterns, clusters)
        health["sampling"] = {
            "patterns": {
                "sample": len(patterns),
                "population": pattern_total,
                "truncated": len(patterns) < pattern_total,
            },
            "clusters": {
                "sample": len(clusters),
                "population": cluster_total,
                "truncated": len(clusters) < cluster_total,
            },
        }
        scope = sorted(sources)
        health.update(
            self.quality_rates(
                library, version, ecosystem, tenant_id=tenant_id, source_ids=scope
            )
        )
        return health

    def mining_diagnostics(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        profile: str | None = None,
        *,
        probe_candidates: set[str] | list[str] | tuple[str, ...] | None = None,
        _ctx: ProfileContext | None = None,
    ) -> dict[str, Any]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        ctx = _ctx or _profile_context(self._conn, vids, profile)
        pids, sources, _profiles = ctx
        health: dict[str, Any] = {}
        scope = sorted(sources)
        health["resolve_kinds"] = self.resolve_distribution(
            library, version, ecosystem, tenant_id=tenant_id, source_ids=scope
        )
        health["confidence"] = self.confidence_distribution(
            library, version, ecosystem, tenant_id=tenant_id, source_ids=scope
        )
        health.update(
            self.quality_rates(
                library, version, ecosystem, tenant_id=tenant_id, source_ids=scope
            )
        )
        if scope:
            marks = ",".join("?" for _ in scope)
            rows = self._conn.execute(
                "SELECT COALESCE(target_status,'resolved_target'), count(*)"
                " FROM call_instances WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND source_id IN ({marks}) AND in_target_api=1"
                " GROUP BY 1 ORDER BY 1",
                (*vids, *scope),
            ).fetchall()
            health["target_status"] = {str(k): int(v) for k, v in rows}
            total = sum(health["target_status"].values())
            health["prefix_candidate_rate"] = (
                round(health["target_status"].get(TARGET_STATUS_PREFIX, 0) / total, 4)
                if total
                else 0.0
            )
        else:
            health["target_status"] = {}
            health["prefix_candidate_rate"] = 0.0
        coverage: dict[str, Any] = {
            "macro": 0,
            "total": 0,
            "ratio": 0.0,
            "by_file": [],
            "by_language": {},
            "branch_interval": {"lower": None, "upper": None},
        }
        health["macro_coverage"] = coverage
        if sources:
            marks = ",".join("?" for _ in sources)
            rows = self._conn.execute(
                "SELECT COALESCE(relation_kind,'direct'), count(*)"
                " FROM call_instances WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND source_id IN ({marks}) GROUP BY 1",
                (*vids, *sorted(sources)),
            ).fetchall()
            relations = {str(kind): int(count) for kind, count in rows}
            unknown = sorted(set(relations) - set(RELATION_KINDS))
            if unknown:
                raise ValueError(f"unknown relation_kind values: {', '.join(unknown)}")
            health["relations"] = {
                kind: relations.get(kind, 0) for kind in RELATION_KINDS
            }
            role_counts: dict[str, int] = {role: 0 for role in CALL_ROLES}
            for raw_roles, count in self._conn.execute(
                "SELECT COALESCE(call_roles,'[]'), count(*)"
                " FROM call_instances WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND source_id IN ({marks}) GROUP BY 1",
                (*vids, *sorted(sources)),
            ).fetchall():
                for role in _parse_json_list(raw_roles):
                    role = str(role)
                    if role not in role_counts:
                        raise ValueError(f"unknown call role value: {role}")
                    role_counts[role] += int(count)
            health["call_roles"] = role_counts
            total = sum(relations.values())
            macro = relations.get("macro", 0)
            macro_entities = {
                str(row[0])
                for row in self._conn.execute(
                    "SELECT qualified_name FROM api_entities WHERE version_id IN ("
                    + ",".join("?" for _ in vids)
                    + ") AND kind='macro'",
                    tuple(vids),
                ).fetchall()
            }
            macro_rows = self._conn.execute(
                "SELECT callee_name, confidence, COALESCE(target_status,''),"
                " COALESCE(resolve_kind,''), count(*) FROM call_instances"
                " WHERE version_id IN ("
                + ",".join("?" for _ in vids)
                + f") AND source_id IN ({marks}) AND relation_kind='macro'"
                " GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC, 1",
                (*vids, *sorted(sources)),
            ).fetchall()
            macro_calls = sum(int(row[4]) for row in macro_rows)
            resolved_macro_calls = sum(
                int(row[4]) for row in macro_rows if str(row[0]) in macro_entities
            )
            covered = {str(row[0]) for row in macro_rows} & macro_entities
            confidence: dict[str, int] = {}
            unresolved: list[dict[str, Any]] = []
            for name, conf, status, kind, count in macro_rows:
                name = str(name)
                confidence[str(conf)] = confidence.get(str(conf), 0) + int(count)
                if (
                    name not in macro_entities
                    or status in (TARGET_STATUS_PREFIX,)
                    or kind == "unresolved"
                ):
                    unresolved.append(
                        {
                            "api": name,
                            "calls": int(count),
                            "target_status": str(status),
                            "resolve_kind": str(kind),
                        }
                    )
            target_calls = sum(health.get("target_status", {}).values())
            coverage.update(
                {
                    "macro": macro,
                    "total": total,
                    "ratio": round(macro / total, 4) if total else 0.0,
                    "macro_calls": macro_calls,
                    "target_calls": target_calls,
                    "target_macro_ratio": (
                        round(macro_calls / target_calls, 4) if target_calls else 0.0
                    ),
                    "target_macro_definitions": len(macro_entities),
                    "covered_macro_definitions": len(covered),
                    "definition_coverage": (
                        round(len(covered) / len(macro_entities), 4)
                        if macro_entities
                        else 0.0
                    ),
                    "resolved_macro_calls": resolved_macro_calls,
                    "macro_resolution_ratio": (
                        round(resolved_macro_calls / macro_calls, 4)
                        if macro_calls
                        else 0.0
                    ),
                    "confidence": confidence,
                    "unresolved_macro_calls": sum(item["calls"] for item in unresolved),
                    "unresolved": unresolved,
                }
            )
        coverage.setdefault("by_file", [])
        coverage["by_language"] = self._macro_coverage_groups(vids, sorted(sources))
        coverage["branch_interval"] = self._macro_branch_interval(vids, sorted(sources))
        coverage["limited"] = (
            coverage["ratio"]
            < float(_setting(self._settings, "macro_coverage_warn_ratio"))
            if coverage["total"]
            else None
        )
        health["parse_rates"] = self._parse_rates(vids)
        health["probe_consistency"] = (
            self._probe_consistency(vids, probe_candidates)
            if probe_candidates is not None
            else {}
        )
        health["facet_counts"] = self._facet_counts(pids)
        health["mining_input"] = self._mining_input_reports(pids)
        return health

    def _mining_input_reports(self, pids: list[int]) -> dict[str, Any]:
        """Per-profile input reports: cap truncation plus dedup folding."""
        if not pids:
            return {}
        import json as _json

        placeholders = ",".join("?" for _ in pids)
        rows = self._conn.execute(
            "SELECT profile_id, fingerprint, truncated, dedup"
            f" FROM mining_run_stats WHERE profile_id IN ({placeholders})",
            tuple(pids),
        ).fetchall()
        out: dict[str, Any] = {}
        for pid, fingerprint, truncated, dedup in rows:
            try:
                trunc = _json.loads(truncated) if truncated else {}
            except ValueError:
                trunc = {}
            try:
                dd = _json.loads(dedup) if dedup else {}
            except ValueError:
                dd = {}
            out[str(pid)] = {
                "fingerprint": str(fingerprint or ""),
                "truncated": trunc if isinstance(trunc, dict) else {},
                "dedup": dd if isinstance(dd, dict) else {},
            }
        return out

    def _macro_coverage_groups(
        self, vids: list[int], sources: list[int]
    ) -> dict[str, dict[str, float | int]]:
        """Macro-to-direct-call ratio grouped by language, directory and profile."""
        if not vids or not sources:
            return {}
        from libref.astminer.config import config_for_suffix

        marks = ",".join("?" for _ in vids)
        source_marks = ",".join("?" for _ in sources)
        rows = self._conn.execute(
            "SELECT caller_file, COALESCE(relation_kind,'direct'), source_id, count(*)"
            " FROM call_instances WHERE version_id IN ("
            + marks
            + f") AND source_id IN ({source_marks})"
            " GROUP BY 1, 2, 3 ORDER BY 1, 2, 3",
            (*vids, *sources),
        ).fetchall()
        grouped: dict[str, dict[str, int]] = {}
        for path, relation, source_id, count in rows:
            suffix = "." + str(path).rpartition(".")[2]
            cfg = config_for_suffix(suffix)
            directory = str(path).rpartition("/")[0] or "(root)"
            for key in (
                f"language:{cfg.name if cfg else 'unknown'}",
                f"directory:{directory}",
                f"source:{source_id}",
            ):
                slot = grouped.setdefault(key, {"macro": 0, "direct": 0})
                slot["macro" if str(relation) == "macro" else "direct"] += int(count)
        return {
            key: {
                **counts,
                "ratio": _ratio(counts["macro"], counts["macro"] + counts["direct"])
                or 0.0,
            }
            for key, counts in sorted(grouped.items())
        }

    def _macro_branch_interval(
        self, vids: list[int], sources: list[int]
    ) -> dict[str, float | int | None]:
        """Observed macro definitions give a lower bound; candidates give an upper bound."""
        if not vids:
            return {"lower": None, "upper": None}
        marks = ",".join("?" for _ in vids)
        rows = self._conn.execute(
            "SELECT qualified_name FROM api_entities WHERE version_id IN ("
            + marks
            + ") AND kind='macro' ORDER BY qualified_name",
            tuple(vids),
        ).fetchall()
        definitions = {str(row[0]) for row in rows}
        if not definitions:
            return {"lower": None, "upper": None}
        covered = 0
        if sources:
            source_marks = ",".join("?" for _ in sources)
            covered = len(
                {
                    str(row[0])
                    for row in self._conn.execute(
                        "SELECT DISTINCT callee_name FROM call_instances"
                        " WHERE version_id IN ("
                        + marks
                        + f") AND source_id IN ({source_marks}) AND relation_kind='macro'",
                        (*vids, *sources),
                    ).fetchall()
                }
                & definitions
            )
        return {
            "lower": _ratio(covered, len(definitions)),
            "upper": 1.0,
            "definitions": len(definitions),
            "covered": covered,
        }

    def _parse_rates(self, vids: list[int]) -> dict[str, dict[str, Any]]:
        """Four-way parse outcome shares per documentation source."""
        if not vids:
            return {}
        try:
            self._conn.execute("SELECT 1 FROM doc_snippet_records LIMIT 0").fetchone()
        except Exception:  # noqa: BLE001 — an absent derived table is empty health data
            return {}
        marks = ",".join("?" for _ in vids)
        rows = self._conn.execute(
            "SELECT source_key, parse_status, count(*) FROM doc_snippet_records"
            " WHERE version_id IN (" + marks + ") GROUP BY 1, 2 ORDER BY 1, 2",
            tuple(vids),
        ).fetchall()
        rates = parse_rate_rows(
            [(str(row[0]), str(row[1]), int(row[2])) for row in rows]
        )
        floor = float(_setting(self._settings, "snippet_parse_min_rate"))
        for row in rates.values():
            row["limited"] = row["parsed"] is not None and float(row["parsed"]) < floor
        return rates

    def _probe_consistency(
        self, vids: list[int], candidates: set[str] | list[str] | tuple[str, ...]
    ) -> dict[str, Any]:
        """Set difference between probe candidates and registered sources."""
        if not vids:
            return probe_registry_diff(candidates, [])
        marks = ",".join("?" for _ in vids)
        rows = self._conn.execute(
            "SELECT DISTINCT source_key, source_url FROM code_sources"
            " WHERE version_id IN (" + marks + ") ORDER BY 1, 2",
            tuple(vids),
        ).fetchall()
        registered = {str(value) for row in rows for value in row if str(value)}
        return {
            **probe_registry_diff(candidates, registered),
            "candidates": len(set(candidates)),
            "registered": len(registered),
        }

    def _sample_clusters(
        self, pids: list[int], cap: int
    ) -> tuple[list[dict[str, Any]], int]:
        """Read a bounded random cluster sample and its population count."""
        if not pids:
            return [], 0
        placeholders = ",".join("?" for _ in pids)
        where = f" WHERE profile_id IN ({placeholders})"
        total = int(
            self._conn.execute(
                "SELECT count(DISTINCT cluster_id) FROM api_clusters" + where,
                tuple(pids),
            ).fetchone()[0]
        )
        ids = [
            int(row[0])
            for row in self._conn.execute(
                "SELECT DISTINCT cluster_id FROM api_clusters"
                + where
                + " ORDER BY random() LIMIT ?",
                (*pids, cap),
            ).fetchall()
        ]
        if not ids:
            return [], total
        marks = ",".join("?" for _ in ids)
        rows = self._conn.execute(
            "SELECT cluster_id, member, size, representative FROM api_clusters"
            f" WHERE profile_id IN ({placeholders}) AND cluster_id IN ({marks})"
            " ORDER BY cluster_id, member",
            (*pids, *ids),
        ).fetchall()
        grouped: dict[int, dict[str, Any]] = {}
        for cid, member, size, rep in rows:
            slot = grouped.setdefault(
                int(cid),
                {
                    "cluster_id": int(cid),
                    "members": [],
                    "size": int(size),
                    "representative": rep,
                },
            )
            slot["members"].append(member)
        return [grouped[cid] for cid in ids if cid in grouped], total

    def resolve_distribution(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        source_ids: list[int] | tuple[int, ...] | set[int] | None = None,
    ) -> dict[str, int]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return {}
        placeholders = ",".join("?" for _ in vids)
        scope_sql, scope_params = _source_scope_sql(source_ids)
        rows = self._conn.execute(
            "SELECT resolve_kind, count(*) FROM call_instances"
            f" WHERE version_id IN ({placeholders}){scope_sql}"
            " GROUP BY resolve_kind ORDER BY resolve_kind",
            (*vids, *scope_params),
        ).fetchall()
        distribution = {str(k or ""): int(c) for k, c in rows}
        unknown = sorted(set(distribution) - set(RESOLVE_KINDS))
        if unknown:
            raise ValueError(f"unknown resolve_kind values: {', '.join(unknown)}")
        return distribution

    def confidence_distribution(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        source_ids: list[int] | tuple[int, ...] | set[int] | None = None,
    ) -> dict[str, int]:
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return {}
        placeholders = ",".join("?" for _ in vids)
        scope_sql, scope_params = _source_scope_sql(source_ids)
        rows = self._conn.execute(
            "SELECT confidence, count(*) FROM call_instances"
            f" WHERE version_id IN ({placeholders}){scope_sql}"
            " GROUP BY confidence ORDER BY confidence",
            (*vids, *scope_params),
        ).fetchall()
        return {str(k or ""): int(c) for k, c in rows}

    def quality_rates(
        self,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        tenant_id: str | None = None,
        source_ids: list[int] | tuple[int, ...] | set[int] | None = None,
    ) -> dict[str, Any]:
        """Quality face: unresolved share, caller linkage, missing signatures."""
        vids = mining_version_ids(self._conn, library, version, ecosystem, tenant_id)
        if not vids:
            return {
                "unresolved_rate": 0.0,
                "caller_link_rate": 0.0,
                "signature_missing_rate": 0.0,
            }
        placeholders = ",".join("?" for _ in vids)
        scope_sql, scope_params = _source_scope_sql(source_ids)
        params = (*vids, *scope_params)
        total_n = int(
            self._conn.execute(
                "SELECT count(*) FROM call_instances"
                f" WHERE version_id IN ({placeholders}){scope_sql}",
                params,
            ).fetchone()[0]
        )
        unresolved_n = int(
            self._conn.execute(
                "SELECT count(*) FROM call_instances"
                f" WHERE version_id IN ({placeholders}){scope_sql}"
                " AND resolve_kind='unresolved'",
                params,
            ).fetchone()[0]
        )
        linked_n = int(
            self._conn.execute(
                "SELECT count(*) FROM call_instances"
                f" WHERE version_id IN ({placeholders}){scope_sql}"
                " AND caller_entity_id IS NOT NULL",
                params,
            ).fetchone()[0]
        )
        entity_exists = (
            "EXISTS (SELECT 1 FROM api_entities ae WHERE ae.version_id=ci.version_id"
            " AND ae.qualified_name=ci.callee_name)"
        )
        signature_missing = (
            "NOT EXISTS (SELECT 1 FROM api_entities ae WHERE ae.version_id=ci.version_id"
            " AND ae.qualified_name=ci.callee_name"
            " AND ae.signature IS NOT NULL AND ae.signature != '')"
        )
        target_call_sql = (
            "SELECT count(*) FROM call_instances ci"
            f" WHERE ci.version_id IN ({placeholders}){scope_sql}"
            " AND ci.in_target_api=1"
        )
        sym_n = int(
            self._conn.execute(
                target_call_sql + f" AND {entity_exists}", params
            ).fetchone()[0]
        )
        missing_n = int(
            self._conn.execute(
                target_call_sql + f" AND {entity_exists} AND {signature_missing}",
                params,
            ).fetchone()[0]
        )
        return {
            "unresolved_rate": (unresolved_n / total_n) if total_n else 0.0,
            "caller_link_rate": (linked_n / total_n) if total_n else 0.0,
            "signature_missing_rate": (missing_n / sym_n) if sym_n else 0.0,
            "caller_edges": self._caller_edge_stats(vids, source_ids),
        }

    def _caller_edge_stats(
        self, vids: list[int], sources: list[int] | tuple[int, ...] | set[int] | None
    ) -> dict[str, Any]:
        """Caller edge presence and same-file density as a read-only observation."""
        if not vids:
            return {
                "linked": 0,
                "same_file_linked": 0,
                "total": 0,
                "edge_density": 0.0,
                "same_file_density": 0.0,
            }
        placeholders = ",".join("?" for _ in vids)
        scope_sql, scope_params = _source_scope_sql(sources)
        params = (*vids, *scope_params)
        total = int(
            self._conn.execute(
                "SELECT count(*) FROM call_instances"
                f" WHERE version_id IN ({placeholders}){scope_sql}",
                params,
            ).fetchone()[0]
        )
        linked = int(
            self._conn.execute(
                "SELECT count(*) FROM call_instances"
                f" WHERE version_id IN ({placeholders}){scope_sql}"
                " AND caller_entity_id IS NOT NULL",
                params,
            ).fetchone()[0]
        )
        same_file = 0
        try:
            same_file = int(
                self._conn.execute(
                    "SELECT count(*) FROM call_instances ci"
                    " JOIN api_entities ae ON ae.id=ci.caller_entity_id"
                    " AND ae.version_id=ci.version_id"
                    f" WHERE ci.version_id IN ({placeholders}){scope_sql}"
                    " AND ci.caller_entity_id IS NOT NULL"
                    " AND ae.file IS NOT NULL AND ae.file != ''"
                    " AND ci.caller_file=ae.file",
                    params,
                ).fetchone()[0]
            )
        except Exception:  # noqa: BLE001 — caller file join is advisory only
            same_file = 0
        return {
            "linked": linked,
            "same_file_linked": same_file,
            "total": total,
            "edge_density": round(linked / total, 4) if total else 0.0,
            "same_file_density": round(same_file / total, 4) if total else 0.0,
        }
