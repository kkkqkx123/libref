"""Shared insight view sets and parameter requirement rules.

Single source of truth for the view vocabulary and the view-to-argument
dependency rules of the mining insight read paths, consumed by both the
Web and MCP exits so validation cannot drift between them.
"""

from __future__ import annotations

CHANNEL_HINT = (
    "resolve the exact qualified name via document retrieval first; "
    "mining reads are exact-only and do not accept short names or natural language"
)

API_VIEWS = ("usage", "related", "args", "common")
PATTERN_VIEWS = (
    "patterns",
    "evidence",
    "tree",
    "clusters",
    "health",
    "diagnostics",
    "labels",
    "snippets",
    "facets",
    "facet_metrics",
    "feature_summary",
    "cluster_labels",
    "drift",
)
DOC_VIEWS = ("features", "links", "coverage", "consistency")
SYMBOL_VIEWS = ("detail", "file", "children", "signature", "resolve")
CALL_VIEWS = ("callee", "caller", "file")
IMPORT_VIEWS = ("importers", "imports")

_API_INSIGHT_VIEWS_REQUIRING_API = ("related", "args")
_SYMBOL_VIEWS_REQUIRING_API = ("file", "children", "signature", "resolve")


def looks_like_fuzzy_api(text: str | None) -> bool:
    """Natural-language input that must go through doc retrieval."""
    if not text:
        return False
    stripped = str(text).strip()
    if not stripped:
        return True
    if any(ch.isspace() for ch in stripped):
        return True
    if any(ord(ch) > 127 for ch in stripped):
        return True
    return len(stripped) > 120


def _check_exact_api(value: str | None, view: str) -> None:
    if looks_like_fuzzy_api(value):
        raise ValueError(
            f"{view} view requires an exact qualified name; " + CHANNEL_HINT
        )


def validate_api_insight(view: str, api: str | None, apis: list[str] | None) -> None:
    """Check api/apis requirements for the api-centric usage views."""
    if view in _API_INSIGHT_VIEWS_REQUIRING_API and not api:
        raise ValueError(f"{view} view requires api; " + CHANNEL_HINT)
    if view == "common" and not api and not apis:
        raise ValueError("common view requires api or apis; " + CHANNEL_HINT)
    _check_exact_api(api, view)
    for candidate in apis or []:
        _check_exact_api(candidate, view)


def _require_pattern(view: str, pattern: list[str] | None) -> None:
    if not pattern:
        raise ValueError(f"{view} view requires a non-empty pattern; " + CHANNEL_HINT)
    for member in pattern:
        if looks_like_fuzzy_api(member):
            raise ValueError(
                f"{view} view requires exact qualified names; " + CHANNEL_HINT
            )


def validate_pattern_insight(
    view: str,
    pattern: list[str] | None,
    facet: str | None = None,
    value: str | None = None,
) -> None:
    """Check pattern requirements for the sequence insight views."""
    if view in ("evidence", "snippets"):
        _require_pattern(view, pattern)
    if view == "facet_metrics" and (not facet or not value):
        raise ValueError("facet_metrics view requires facet and value")


def validate_symbol_insight(view: str, api: str | None, apis: list[str] | None) -> None:
    """Check api/apis requirements for the symbol detail views."""
    if view == "detail" and not api and not apis:
        raise ValueError("detail view requires api or apis; " + CHANNEL_HINT)
    if view == "resolve" and not api:
        raise ValueError(
            "resolve view requires api as query text; "
            "debug and fallback only, not part of the formal retrieval chain; "
            + CHANNEL_HINT
        )
    if view in _SYMBOL_VIEWS_REQUIRING_API and not api:
        raise ValueError(f"{view} view requires api; " + CHANNEL_HINT)
    if view != "resolve":
        _check_exact_api(api, view)
        for candidate in apis or []:
            _check_exact_api(candidate, view)


def require_api(view: str, api: str | None) -> None:
    """Check that an api-scoped view received its api argument."""
    if not api:
        raise ValueError(f"{view} view requires api; " + CHANNEL_HINT)
    _check_exact_api(api, view)
