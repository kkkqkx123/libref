"""MCP tools for mining."""

from __future__ import annotations

from typing import Any, Literal

from libref.limits import (
    INSIGHT_ROWS,
    LISTING_DEFAULT,
    require_limit,
)
from libref.mcp_server.context import (
    _as_error,
    _items,
)
from libref.services.code.mining_read.views import (
    require_api,
    validate_api_insight,
    validate_pattern_insight,
    validate_symbol_insight,
)


def register(mcp, ctx, wrap) -> dict[str, object]:
    _principal = ctx.principal
    _tenant = ctx.tenant
    _make_bundle = ctx.make_bundle
    _close = ctx.close

    def api_insight(
        view: Literal["usage", "related", "args", "common"],
        api: str | None = None,
        apis: list[str] | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        profile: str | None = None,
        include_ambiguous: bool = False,
        resolve_kinds: list[str] | None = None,
        relation_kinds: list[str] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
    ) -> dict[str, Any]:
        """API-centric usage: frequency ranking, co-occurring APIs, argument shapes."""
        validate_api_insight(view, api, apis)
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        _rca, _bundlea, _sca = _make_bundle()
        try:
            try:
                return _items(
                    _bundlea["mining"].api_insight(
                        view,
                        api,
                        apis=apis,
                        library=library,
                        version=version,
                        ecosystem=ecosystem,
                        limit=limit,
                        profile=profile,
                        include_ambiguous=include_ambiguous,
                        resolve_kinds=resolve_kinds,
                        relation_kinds=relation_kinds,
                        min_args=min_args,
                        max_args=max_args,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rca, _sca)
        except Exception as exc:
            raise _as_error(exc) from exc

    def pattern_insight(
        view: Literal[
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
        ],
        pattern: list[str] | None = None,
        containing: list[str] | None = None,
        ordered: bool | None = None,
        prefix: str | None = None,
        api: str | None = None,
        value: str | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        per_file_limit: int | None = None,
        dedup: bool | None = None,
        profile: str | None = None,
        facet: str | None = None,
        compare_profile: str | None = None,
        min_support: int | None = None,
        max_support: int | None = None,
        min_len: int | None = None,
        max_len: int | None = None,
        exclude: list[str] | None = None,
        file: str | None = None,
        confidence: list[str] | str | None = None,
        min_hits: int | None = None,
        category: str | None = None,
        workflow: str | None = None,
        order_by_support: bool | None = None,
        min_calls: int | None = None,
        min_scopes: int | None = None,
    ) -> dict[str, Any]:
        """Sequence and structure insight: patterns, evidence, tree, clusters, facets.

        Mining reads are exact-only; resolve the exact qualified name via
        document retrieval first. Symbol resolve is debug and fallback only.
        """
        validate_pattern_insight(view, pattern, facet=facet, value=value)
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        require_limit(per_file_limit, low=1, high=20)
        _rcp, _bundlep, _scp = _make_bundle()
        try:
            try:
                return _items(
                    _bundlep["mining"].pattern_insight(
                        view,
                        pattern=pattern,
                        containing=containing,
                        ordered=ordered,
                        prefix=prefix,
                        api=api,
                        value=value,
                        library=library,
                        version=version,
                        ecosystem=ecosystem,
                        limit=limit,
                        per_file_limit=per_file_limit,
                        dedup=dedup,
                        profile=profile,
                        facet=facet,
                        compare_profile=compare_profile,
                        min_support=min_support,
                        max_support=max_support,
                        min_len=min_len,
                        max_len=max_len,
                        exclude=exclude,
                        file=file,
                        confidence=confidence,
                        min_hits=min_hits,
                        category=category,
                        workflow=workflow,
                        order_by_support=order_by_support,
                        min_calls=min_calls,
                        min_scopes=min_scopes,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rcp, _scp)
        except Exception as exc:
            raise _as_error(exc) from exc

    def doc_insight(
        view: Literal["features", "links", "coverage", "consistency"],
        library: str,
        version: str,
        ecosystem: str | None = None,
        profile: str | None = None,
        facet: str | None = None,
        api: str | None = None,
        pattern: str | None = None,
        verdict: str | None = None,
        block_type: str | None = None,
        document_id: int | None = None,
        limit: int = LISTING_DEFAULT,
    ) -> dict[str, Any]:
        """Document insight: block facets, API alignment, pattern coverage, and verdicts."""
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        _rcd, _bundled, _scd = _make_bundle()
        try:
            try:
                return _items(
                    _bundled["doc_insight"].insight(
                        library,
                        version,
                        view=view,
                        ecosystem=ecosystem,
                        profile=profile,
                        facet=facet,
                        api=api,
                        pattern=pattern,
                        verdict=verdict,
                        block_type=block_type,
                        document_id=document_id,
                        limit=limit,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rcd, _scd)
        except Exception as exc:
            raise _as_error(exc) from exc

    def symbol_insight(  # resolve is debug and fallback only, not a formal entry
        view: Literal["detail", "file", "children", "signature", "resolve"],
        api: str | None = None,
        apis: list[str] | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """Symbol detail views over version-scoped entities."""
        validate_symbol_insight(view, api, apis)
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        _rcs, _bundles, _scs = _make_bundle()
        try:
            try:
                return _items(
                    _bundles["mining"].symbol_insight(
                        view,
                        api,
                        apis=apis,
                        library=library,
                        version=version,
                        ecosystem=ecosystem,
                        limit=limit,
                        offset=offset,
                        profile=profile,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rcs, _scs)
        except Exception as exc:
            raise _as_error(exc) from exc

    def call_insight(
        view: Literal["callee", "caller", "file"],
        api: str | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        include_ambiguous: bool = False,
        resolve_kinds: list[str] | None = None,
        relation_kinds: list[str] | None = None,
        min_args: int | None = None,
        max_args: int | None = None,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """Bidirectional call views with shared mining filters."""
        require_api(view, api)
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        _rcc, _bundlec, _scc = _make_bundle()
        try:
            try:
                return _items(
                    _bundlec["mining"].call_insight(
                        view,
                        api,
                        library=library,
                        version=version,
                        ecosystem=ecosystem,
                        limit=limit,
                        offset=offset,
                        include_ambiguous=include_ambiguous,
                        resolve_kinds=resolve_kinds,
                        relation_kinds=relation_kinds,
                        min_args=min_args,
                        max_args=max_args,
                        profile=profile,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rcc, _scc)
        except Exception as exc:
            raise _as_error(exc) from exc

    def import_insight(
        view: Literal["importers", "imports"],
        api: str | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """Import edge views for fan-in and fan-out."""
        require_api(view, api)
        require_limit(limit, low=1, high=INSIGHT_ROWS)
        _rci, _bundlei, _sci = _make_bundle()
        try:
            try:
                return _items(
                    _bundlei["mining"].import_insight(
                        view,
                        api,
                        library=library,
                        version=version,
                        ecosystem=ecosystem,
                        limit=limit,
                        offset=offset,
                        profile=profile,
                        tenant_id=_tenant(_principal()),
                    )
                )
            finally:
                _close(_rci, _sci)
        except Exception as exc:
            raise _as_error(exc) from exc

    def mining_diagnostics(
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """Diagnostic detail for troubleshooting; never affects ranking."""
        _rch, _bundleh, _sch = _make_bundle()
        try:
            try:
                return _bundleh["mining"].mining_diagnostics(
                    library=library,
                    version=version,
                    ecosystem=ecosystem,
                    profile=profile,
                    tenant_id=_tenant(_principal()),
                )
            finally:
                _close(_rch, _sch)
        except Exception as exc:
            raise _as_error(exc) from exc

    def mining_health(
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """Reuse signals only; diagnostics are separate and never affect ranking."""
        _rch, _bundleh, _sch = _make_bundle()
        try:
            try:
                return _bundleh["mining"].mining_health(
                    library=library,
                    version=version,
                    ecosystem=ecosystem,
                    profile=profile,
                    tenant_id=_tenant(_principal()),
                )
            finally:
                _close(_rch, _sch)
        except Exception as exc:
            raise _as_error(exc) from exc

    return {
        "api_insight": api_insight,
        "pattern_insight": pattern_insight,
        "doc_insight": doc_insight,
        "symbol_insight": symbol_insight,
        "call_insight": call_insight,
        "import_insight": import_insight,
        "mining_health": mining_health,
        "mining_diagnostics": mining_diagnostics,
    }
