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
        return mine_patterns(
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

    return runner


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
