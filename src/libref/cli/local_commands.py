"""Server-local commands for direct indexing, probing and mining."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from libref.cli.common import _build_vector, _connect, _load_settings
from libref.errors import invalid_argument


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _repeat(values: list[str] | None) -> list[str] | None:
    return list(values) if values else None


def _parse_json_object(raw: str | None, field: str) -> dict | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return dict(raw)
    try:
        parsed = json.loads(str(raw))
    except ValueError as exc:
        raise ValueError(f"invalid {field} JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"invalid {field} JSON: object required")
    return parsed


def cmd_index_repo(args: argparse.Namespace) -> int:
    """Index a repository from a host path; remote sources use index requests."""
    from libref.services.code.code_ingest import index_repo

    source = str(args.source)
    if source.startswith(("http://", "https://", "git+")):
        raise invalid_argument(
            "remote repositories must be submitted with librefctl request submit",
            field="source",
        )
    settings = _load_settings(args)
    vec_store, embed = _build_vector(settings)
    conn = _connect(settings)
    try:
        counts = index_repo(
            conn,
            args.library,
            args.version,
            source,
            update=bool(args.update),
            repos_dir=Path(settings.repos_dir),
            ecosystem=args.ecosystem or "custom",
            resolved_from="explicit",
            registry_confirmed=False,
            repos_quota_mb=settings.repos_quota_mb,
            settings=settings,
            vec_store=vec_store,
            embed=embed,
            fresh=bool(args.fresh),
            subdir=args.subdir,
            only_files=_repeat(args.only_file),
            exclude_patterns=_repeat(args.exclude_pattern),
            max_files=args.max_files,
            source_role=args.source_role,
            target_filter={
                "prefixes": _repeat(args.target_prefix) or [],
                "names": _repeat(args.target_name) or [],
            },
        )
    finally:
        conn.close()
    for outcome, count in counts.items():
        print(f"{outcome}: {count}")
    return 0


def cmd_probe_repo(args: argparse.Namespace) -> int:
    """Inspect a repository layout without parsing or storing it."""
    from libref.services.code.probe import probe_repo

    settings = _load_settings(args)
    probe = probe_repo(
        args.source,
        settings=settings,
        subdir=args.subdir,
        max_files=args.max_files,
        sample_limit=args.sample_limit,
        only_files=_repeat(args.only_file),
        exclude_patterns=_repeat(args.exclude_pattern),
        tree_depth=args.tree_depth,
        samples_per_dir=args.samples_per_dir,
        target_symbols=_repeat(args.target_symbol),
    )
    _print_json(probe.model_dump())
    return 0


def cmd_probe_register_repo(args: argparse.Namespace) -> int:
    """Persist a probed repository selection as a corpus source; local paths stay CLI-only."""
    from libref.services.code.probe_register import register_repo_source_from_probe

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        out = register_repo_source_from_probe(
            conn,
            library=args.library,
            version=args.version,
            ecosystem=args.ecosystem or "custom",
            source=args.source,
            commit_sha=args.commit_sha or "",
            subdir=args.subdir,
            only_files=_repeat(args.only_file),
            exclude_patterns=_repeat(args.exclude_pattern),
            source_role=args.source_role,
            target_prefixes=_repeat(args.target_prefix),
            target_names=_repeat(args.target_name),
            declared_library_version=args.declared_library_version,
            version_required=bool(args.version_required),
            limits=_parse_json_object(args.limits, "limits"),
            weight=args.weight,
            allow_local=True,
        )
    finally:
        conn.close()
    _print_json(out)
    return 0


def cmd_probe_register_doc(args: argparse.Namespace) -> int:
    """Persist probed documentation pages as a snippet source."""
    from libref.services.code.probe_register import register_doc_source_from_probe

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        out = register_doc_source_from_probe(
            conn,
            library=args.library,
            version=args.version,
            ecosystem=args.ecosystem or "custom",
            start_url=args.start_url,
            pages=_repeat(args.page),
            scope=_parse_json_object(args.scope, "scope"),
            max_pages=args.max_pages,
            source_role=args.source_role,
            target_prefixes=_repeat(args.target_prefix),
            target_names=_repeat(args.target_name),
            code_rules=_parse_json_object(args.code_rules, "code_rules"),
            limits=_parse_json_object(args.limits, "limits"),
            weight=args.weight,
        )
    finally:
        conn.close()
    _print_json(out)
    return 0


def cmd_mine(args: argparse.Namespace) -> int:
    """Run sequence mining directly against local source evidence."""
    from libref.services.code.mining_refresh import (
        DEFAULT_MAXLEN,
        DEFAULT_MINLEN,
        DEFAULT_MINSUP,
        mine_patterns,
    )

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        results = mine_patterns(
            conn,
            args.library,
            args.version,
            ecosystem=args.ecosystem,
            minsup=DEFAULT_MINSUP if args.minsup is None else args.minsup,
            topn=args.topn,
            maxlen=DEFAULT_MAXLEN if args.maxlen is None else args.maxlen,
            minlen=DEFAULT_MINLEN if args.minlen is None else args.minlen,
            include_ambiguous=bool(args.include_ambiguous),
            cluster_threshold=(
                args.cluster_threshold
                if args.cluster_threshold is not None
                else settings.cluster_threshold
            ),
            cluster_min_size=(
                args.cluster_min_size
                if args.cluster_min_size is not None
                else settings.cluster_min_size
            ),
            resolve_kinds=args.resolve_kind,
            min_args=args.min_args,
            max_args=args.max_args,
            profile=args.profile,
            source_roles=args.source_role,
            macro_policy=args.macro_policy,
        )
    finally:
        conn.close()
    for item in results:
        print(f"{item['support']} {json.dumps(item['pattern'], ensure_ascii=False)}")
    return 0


def cmd_induce_labels(args: argparse.Namespace) -> int:
    """Induce labels directly with the locally configured chat endpoint."""
    from libref.services.code.mining_refresh import induce_labels

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        out = asyncio.run(
            induce_labels(
                conn,
                settings,
                args.library,
                args.version,
                ecosystem=args.ecosystem,
                topn=args.topn,
                include_ambiguous=bool(args.include_ambiguous),
                profile=args.profile,
                macro_policy=args.macro_policy,
            )
        )
    finally:
        conn.close()
    _print_json(out)
    return 0


def cmd_mining_insight(args: argparse.Namespace) -> int:
    """Read-only mining insight for local debugging; reuses the service read model."""
    from libref.services.code.mining_read import MiningReadService

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        svc = MiningReadService(conn, settings)
        kind = str(getattr(args, "kind", "pattern") or "pattern")
        view = str(getattr(args, "view", "") or "")
        pattern = list(getattr(args, "pattern", None) or []) or None
        containing = list(getattr(args, "containing", None) or []) or None
        api = getattr(args, "api", None)
        apis = list(getattr(args, "apis", None) or []) or None
        payload: Any
        if kind == "api":
            payload = svc.api_insight(
                view or "usage",
                api,
                apis=apis,
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                limit=args.limit,
                profile=args.profile,
                include_ambiguous=bool(getattr(args, "include_ambiguous", False)),
                resolve_kinds=getattr(args, "resolve_kind", None),
                relation_kinds=getattr(args, "relation_kind", None),
                min_args=getattr(args, "min_args", None),
                max_args=getattr(args, "max_args", None),
            )
        elif kind == "symbol":
            payload = svc.symbol_insight(
                view or "detail",
                api,
                apis=apis,
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                limit=args.limit,
                offset=getattr(args, "offset", None) or 0,
                profile=args.profile,
            )
        elif kind == "call":
            payload = svc.call_insight(
                view or "callee",
                api,
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                limit=args.limit,
                offset=getattr(args, "offset", None) or 0,
                profile=args.profile,
                include_ambiguous=bool(getattr(args, "include_ambiguous", False)),
                resolve_kinds=getattr(args, "resolve_kind", None),
                relation_kinds=getattr(args, "relation_kind", None),
                min_args=getattr(args, "min_args", None),
                max_args=getattr(args, "max_args", None),
            )
        elif kind == "import":
            payload = svc.import_insight(
                view or "importers",
                api,
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                limit=args.limit,
                offset=getattr(args, "offset", None) or 0,
                profile=args.profile,
            )
        elif kind == "health":
            payload = svc.mining_health(
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                profile=args.profile,
            )
        elif kind == "diagnostics":
            payload = svc.mining_diagnostics(
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                profile=args.profile,
            )
        else:
            payload = svc.pattern_insight(
                view or "patterns",
                pattern=pattern,
                containing=containing,
                ordered=getattr(args, "ordered", None),
                prefix=getattr(args, "prefix", None),
                api=api,
                value=getattr(args, "value", None),
                library=args.library,
                version=args.version,
                ecosystem=args.ecosystem,
                limit=args.limit,
                per_file_limit=getattr(args, "per_file_limit", None),
                dedup=getattr(args, "dedup", None),
                profile=args.profile,
                facet=getattr(args, "facet", None),
                compare_profile=getattr(args, "compare_profile", None),
                min_support=getattr(args, "min_support", None),
                max_support=getattr(args, "max_support", None),
                min_len=getattr(args, "min_len", None),
                max_len=getattr(args, "max_len", None),
                exclude=getattr(args, "exclude", None),
                file=getattr(args, "file", None),
                confidence=getattr(args, "confidence", None),
                min_hits=getattr(args, "min_hits", None),
                category=getattr(args, "category", None),
                workflow=getattr(args, "workflow", None),
                order_by_support=getattr(args, "order_by_support", None),
                min_calls=getattr(args, "min_calls", None),
                min_scopes=getattr(args, "min_scopes", None),
            )
    finally:
        conn.close()
    _print_json(payload)
    return 0


def cmd_doc_features(args: argparse.Namespace) -> int:
    """Rebuild document-derived features for one stored version."""
    from libref.services.docs.feature_refresh import refresh_doc_features

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        counts = refresh_doc_features(
            conn,
            args.library,
            args.version,
            ecosystem=args.ecosystem,
            profile=args.profile,
            scope=args.scope,
            settings=settings,
        )
    finally:
        conn.close()
    _print_json(counts)
    return 0
