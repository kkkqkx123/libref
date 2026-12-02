"""Probe-to-source registration: turn probe selections into idempotent corpus sources.

Probes stay read-only; this module is the only writer on the registration path.
A source identity of address, commit, selection rules, target filter and limit
declaration makes repeat registrations return the same row.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any


def apply_file_selection(
    files: list[str],
    *,
    subdir: str | None = None,
    only_files: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Deterministic file filter shared by probing and registration."""
    base = (subdir or "").strip().strip("/")
    if base:
        kept = [path for path in files if path == base or path.startswith(base + "/")]
    else:
        kept = list(files)
    unmatched: list[str] = []
    if only_files is not None:
        wanted = set(only_files)
        unmatched = [item for item in only_files if item not in set(files)]
        kept = [item for item in kept if item in wanted]
    if exclude_patterns is not None:
        compiled = [re.compile(item) for item in exclude_patterns]
        kept = [
            path for path in kept if not any(expr.search(path) for expr in compiled)
        ]
    return kept, unmatched


def _normalize_source(source: str) -> str:
    return str(source or "").strip().removeprefix("git+").rstrip("/")


def _is_local_path(source: str) -> bool:
    try:
        return Path(str(source)).is_dir()
    except OSError:
        return False


def _require_remote_address(source: str) -> str:
    normalized = _normalize_source(source)
    if re.match(r"^(https?://|ssh://|git@|[^/]+@[^:]+:)", normalized):
        return normalized
    raise ValueError("source registration requires a parseable remote address")


def _selection_key(parts: Any) -> str:
    import json as _json

    blob = _json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def _validate_only_files(only_files: list[str] | None) -> list[str] | None:
    if only_files is None:
        return None
    items = list(only_files)
    if not items or any(
        not isinstance(item, str) or not item.strip() for item in items
    ):
        raise ValueError("only_files must be a non-empty string list")
    return items


def _validate_exclude_patterns(patterns: list[str] | None) -> list[str] | None:
    if patterns is None:
        return None
    items = list(patterns)
    if not items or any(
        not isinstance(item, str) or not item.strip() for item in items
    ):
        raise ValueError("exclude_patterns must be a non-empty string list")
    for item in items:
        try:
            re.compile(item)
        except re.error as exc:
            raise ValueError(f"invalid exclude pattern: {exc}") from exc
    return items


def register_repo_source_from_probe(
    conn,
    *,
    library: str,
    version: str,
    ecosystem: str = "custom",
    tenant_id: str = "default",
    source: str,
    commit_sha: str = "",
    subdir: str | None = None,
    only_files: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
    source_role: str = "reference_project",
    origin_kind: str = "repo_file",
    target_prefixes: list[str] | None = None,
    target_names: list[str] | None = None,
    declared_library_version: str | None = None,
    version_required: bool = False,
    limits: dict | None = None,
    weight: Any = None,
    allow_local: bool = False,
) -> dict[str, Any]:
    """Persist a probed repository selection as an idempotent corpus source."""
    from libref.services.code.usage_sources import normalize_limits, register_source
    from libref.services.registry.libraries import LibraryService

    if not str(library or "").strip():
        raise ValueError("library is empty")
    if not str(version or "").strip():
        raise ValueError("version is empty")
    if not str(source or "").strip():
        raise ValueError("source is empty")
    only_list = _validate_only_files(only_files)
    exclude_list = _validate_exclude_patterns(exclude_patterns)
    prefixes = sorted(
        {str(v).strip() for v in (target_prefixes or []) if str(v).strip()}
    )
    names = sorted({str(v).strip() for v in (target_names or []) if str(v).strip()})
    if _is_local_path(source):
        if not allow_local:
            raise ValueError("local repository paths are CLI-only; pass a remote URL")
        source_url = str(Path(source).resolve())
        commit = str(commit_sha or "")
    else:
        source_url = _require_remote_address(source)
        commit = str(commit_sha or "").strip()
        if not commit:
            raise ValueError("remote source registration requires a commit sha")
    selection = {
        "subdir": (subdir or "").strip().strip("/") or None,
        "only_files": only_list,
        "exclude_patterns": exclude_list,
    }
    target_filter: dict[str, Any] = {"prefixes": prefixes, "names": names}
    if declared_library_version is not None:
        target_filter["declared_library_version"] = str(declared_library_version)
    if version_required:
        target_filter["version_required"] = True
    norm_limits = normalize_limits(source_role, limits)
    key_parts = [
        source_url,
        commit,
        selection,
        target_filter,
        norm_limits,
        str(source_role),
        str(origin_kind),
    ]
    source_key = f"probe-repo:{_selection_key(key_parts)}"
    _library_id, version_id = LibraryService(conn).ensure_library_version(
        str(library), str(version), ecosystem or "custom", tenant_id=tenant_id
    )
    source_id = register_source(
        conn,
        version_id=version_id,
        source_key=source_key,
        source_role=source_role,
        origin_kind=origin_kind,
        source_url=source_url,
        commit_sha=commit,
        selection=selection,
        target_filter=target_filter,
        weight=weight,
        limits=norm_limits,
        tenant_id=tenant_id,
    )
    conn.commit()
    return {
        "source_id": int(source_id),
        "source_key": source_key,
        "version_id": int(version_id),
        "source_url": source_url,
        "commit_sha": commit,
    }


def register_doc_source_from_probe(
    conn,
    *,
    library: str,
    version: str,
    ecosystem: str = "custom",
    tenant_id: str = "default",
    start_url: str,
    pages: list[str] | None = None,
    scope: dict | None = None,
    max_pages: int | None = None,
    source_role: str = "doc_snippet",
    origin_kind: str = "html_code_block",
    target_prefixes: list[str] | None = None,
    target_names: list[str] | None = None,
    code_rules: dict | None = None,
    limits: dict | None = None,
    weight: Any = None,
) -> dict[str, Any]:
    """Persist probed documentation pages as an idempotent snippet source."""
    from libref.services.code.usage_sources import normalize_limits, register_source
    from libref.services.registry.libraries import LibraryService

    if not str(library or "").strip():
        raise ValueError("library is empty")
    if not str(version or "").strip():
        raise ValueError("version is empty")
    normalized = str(start_url or "").strip()
    if not re.match(r"^https?://", normalized):
        raise ValueError("doc source registration requires a parseable http(s) address")
    page_list: list[str] | None = None
    if pages is not None:
        page_list = [str(item) for item in pages if str(item).strip()]
        if not page_list:
            raise ValueError("pages must be a non-empty string list")
    if max_pages is not None and (
        not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1
    ):
        raise ValueError("max_pages must be a positive integer")
    prefixes = sorted(
        {str(v).strip() for v in (target_prefixes or []) if str(v).strip()}
    )
    names = sorted({str(v).strip() for v in (target_names or []) if str(v).strip()})
    selection: dict[str, Any] = {
        "start_url": normalized,
        "pages": page_list,
        "scope": dict(scope or {}),
        "max_pages": max_pages,
        "code_rules": dict(code_rules or {}),
    }
    target_filter: dict[str, Any] = {"prefixes": prefixes, "names": names}
    norm_limits = normalize_limits(source_role, limits)
    key_parts = [
        normalized,
        selection,
        target_filter,
        norm_limits,
        str(source_role),
        str(origin_kind),
    ]
    source_key = f"probe-doc:{_selection_key(key_parts)}"
    _library_id, version_id = LibraryService(conn).ensure_library_version(
        str(library), str(version), ecosystem or "custom", tenant_id=tenant_id
    )
    source_id = register_source(
        conn,
        version_id=version_id,
        source_key=source_key,
        source_role=source_role,
        origin_kind=origin_kind,
        source_url=normalized,
        commit_sha="",
        selection=selection,
        target_filter=target_filter,
        weight=weight,
        limits=norm_limits,
        tenant_id=tenant_id,
    )
    conn.commit()
    return {
        "source_id": int(source_id),
        "source_key": source_key,
        "version_id": int(version_id),
        "source_url": normalized,
    }
