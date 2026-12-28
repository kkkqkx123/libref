"""Operator-facing configuration view and updates for the web admin console."""

from __future__ import annotations

from typing import Any

from libref.config import LibrefSettings
from libref.config_defaults import FRONTEND_WRITABLE_FIELDS, SECTION_FIELDS
from libref.config_loader import (
    load_settings,
    persist_frontend_overrides,
    redacted_dict,
    settings_fingerprint,
    settings_sources,
)


def config_view(settings: LibrefSettings) -> dict[str, Any]:
    """Redacted effective snapshot with per-field sources, sections and the writable set."""
    return {
        "fingerprint": settings_fingerprint(settings),
        "values": redacted_dict(settings),
        "sources": settings_sources(),
        "sections": {name: sorted(fields) for name, fields in SECTION_FIELDS.items()},
        "writable_fields": sorted(FRONTEND_WRITABLE_FIELDS),
    }


def update_frontend_config(
    settings: LibrefSettings, updates: dict[str, Any]
) -> LibrefSettings:
    """Validate the merged snapshot, persist the updates, and reload the effective settings."""
    if not updates:
        raise ValueError("no writable fields provided")
    rejected = sorted(set(updates) - FRONTEND_WRITABLE_FIELDS)
    if rejected:
        raise ValueError(
            f"config keys are not frontend-writable: {', '.join(rejected)}"
        )
    if "registry_mirror" in updates:
        from libref.crawler.registry import REGISTRY_MIRRORS

        if updates["registry_mirror"] not in REGISTRY_MIRRORS:
            raise ValueError(f"unknown registry mirror: {updates['registry_mirror']}")
    if "http_proxy" in updates:
        value = updates["http_proxy"]
        if value not in (None, "") and not isinstance(value, str):
            raise ValueError("http_proxy must be a string or null")
    if "no_proxy" in updates:
        value = updates["no_proxy"]
        if value not in (None, "") and not isinstance(value, str):
            raise ValueError("no_proxy must be a string or null")
    if "registry_bases" in updates or "registry_search_bases" in updates:
        for key in ("registry_bases", "registry_search_bases"):
            if key in updates and not isinstance(updates[key], dict):
                raise ValueError(f"{key} must be a mapping")
    if "mcp_enabled_tools" in updates:
        value = updates["mcp_enabled_tools"]
        if value is not None and not isinstance(value, list):
            raise ValueError("mcp_enabled_tools must be a list or null")
    if "mcp_disabled_tools" in updates:
        value = updates["mcp_disabled_tools"]
        if not isinstance(value, list):
            raise ValueError("mcp_disabled_tools must be a list")
    for key in ("rrf_w_fts", "rrf_w_vec"):
        if key in updates:
            value = updates[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"{key} must be a number")
            if value < 0 or value > 100:
                raise ValueError(f"{key} must be within [0, 100]")
    if "usage_coverage_alpha" in updates:
        value = updates["usage_coverage_alpha"]
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError("usage_coverage_alpha must be a number")
        if value < 0 or value > 1:
            raise ValueError("usage_coverage_alpha must be within [0, 1]")
    for key in ("rerank_candidate_limit", "rerank_top_n"):
        if key in updates:
            value = updates[key]
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{key} must be a positive integer")
    if "embedding_api_base" in updates or "chat_api_base" in updates:
        for key in ("embedding_api_base", "chat_api_base"):
            if key in updates:
                value = updates[key]
                if value not in (None, ""):
                    try:
                        from urllib.parse import urlsplit

                        if not urlsplit(value).scheme:
                            raise ValueError
                    except ValueError:
                        raise ValueError(f"{key} must be a URL or null")
    merged = settings.model_dump()
    merged.update(updates)
    LibrefSettings(**merged)  # validate the whole merged snapshot before writing
    persist_frontend_overrides(updates)
    return load_settings()
