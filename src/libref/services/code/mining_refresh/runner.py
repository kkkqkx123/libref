"""Job runners for mining and label induction."""

from __future__ import annotations

from libref.services.code.mining_refresh.induction import induce_labels
from libref.services.code.mining_refresh.params import (
    INDUCE_LABELS_JOB_KIND,
    MINE_PATTERNS_JOB_KIND,
    resolve_mining_params,
)
from libref.services.code.mining_refresh.patterns import mine_patterns


def build_mine_runner(settings, conn):
    """Build the mining job consumer function, handling only mine_patterns, decoupled from source indexing."""

    async def runner(job):
        if job.kind != MINE_PATTERNS_JOB_KIND:
            raise ValueError(f"unsupported job kind: {job.kind}")
        p = job.params
        bounded = resolve_mining_params(
            {
                "minsup": p.get("minsup"),
                "minlen": p.get("minlen"),
                "maxlen": p.get("maxlen"),
                "topn": p.get("topn"),
            }
        )
        patterns = mine_patterns(
            conn,
            p["library"],
            p["version"],
            ecosystem=p.get("ecosystem"),
            minsup=int(bounded["minsup"]),
            topn=bounded["topn"],
            maxlen=int(bounded["maxlen"]),
            minlen=int(bounded["minlen"]),
            max_gap=int(
                p.get("max_gap")
                if p.get("max_gap") is not None
                else settings.pattern_max_gap
            ),
            include_ambiguous=bool(p.get("include_ambiguous", False)),
            include_unconfirmed=bool(p.get("include_unconfirmed", False)),
            cluster_threshold=float(
                p.get("cluster_threshold")
                if p.get("cluster_threshold") is not None
                else settings.cluster_threshold
            ),
            cluster_min_size=int(
                p.get("cluster_min_size")
                if p.get("cluster_min_size") is not None
                else settings.cluster_min_size
            ),
            resolve_kinds=p.get("resolve_kinds"),
            min_args=p.get("min_args"),
            max_args=p.get("max_args"),
            profile=p.get("profile"),
            source_roles=p.get("source_roles"),
            relation_kinds=p.get("relation_kinds"),
            macro_policy=p.get("macro_policy"),
        )
        return {"patterns": patterns, "report": _run_report(conn, p)}


def _run_report(conn, params) -> dict:
    """Latest per-profile input report for the mined version."""
    import json as _json

    try:
        from libref.services.registry.libraries import mining_version_ids

        vids = mining_version_ids(
            conn,
            params.get("library"),
            params.get("version"),
            params.get("ecosystem"),
            None,
        )
        if not vids:
            return {}
        marks = ",".join("?" for _ in vids)
        rows = conn.execute(
            "SELECT profile_id, fingerprint, truncated, dedup FROM mining_run_stats"
            f" WHERE version_id IN ({marks}) ORDER BY profile_id",
            tuple(vids),
        ).fetchall()
    except Exception:  # noqa: BLE001 -- job result keeps patterns on lookup failure
        return {}
    report: dict[str, dict] = {}
    for pid, fingerprint, truncated, dedup in rows:
        try:
            trunc = _json.loads(truncated) if truncated else {}
        except ValueError:
            trunc = {}
        try:
            dd = _json.loads(dedup) if dedup else {}
        except ValueError:
            dd = {}
        report[str(pid)] = {
            "fingerprint": str(fingerprint or ""),
            "truncated": trunc if isinstance(trunc, dict) else {},
            "dedup": dd if isinstance(dd, dict) else {},
        }
    return report


def build_induce_runner(settings, conn):
    """Build the induction job consumer."""

    async def runner(job):
        if job.kind != INDUCE_LABELS_JOB_KIND:
            raise ValueError(f"unsupported job kind: {job.kind}")
        p = job.params
        return await induce_labels(
            conn,
            settings,
            p["library"],
            p["version"],
            ecosystem=p.get("ecosystem"),
            topn=p.get("topn"),
            include_ambiguous=bool(p.get("include_ambiguous", False)),
            include_unconfirmed=bool(p.get("include_unconfirmed", False)),
            profile=p.get("profile"),
            macro_policy=p.get("macro_policy"),
        )

    return runner
