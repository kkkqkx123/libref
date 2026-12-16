"""Web routes for mining."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import Depends, Query, Request

from libref.limits import LISTING_DEFAULT
from libref.services.code.mining_read.views import (
    require_api,
    validate_api_insight,
    validate_pattern_insight,
    validate_symbol_insight,
)
from libref.web.api import (
    ApiInsightQuery,
    ApiInsightResult,
    CallInsightQuery,
    CallInsightResult,
    DocInsightQuery,
    DocInsightResult,
    ImportInsightQuery,
    ImportInsightResult,
    MiningDiagnosticsRow,
    MiningHealthResponse,
    PatternInsightQuery,
    PatternInsightResult,
    SymbolInsightQuery,
    SymbolInsightResult,
    insight_envelope,
)
from libref.web.errors import ApiRejection
from libref.web.request_context import (
    _guard,
    _tenant_of,
    close_rc,
)


def register(app, ctx) -> None:
    _need = ctx.need
    _req_bundle = ctx.req_bundle

    @app.get("/api-insight", response_model=ApiInsightResult)
    def api_insight(
        request: Request,
        view: Literal["usage", "related", "args", "common"],
        api: str | None = None,
        apis: Annotated[list[str] | None, Query()] = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        profile: str | None = None,
        include_ambiguous: bool = False,
        resolve_kinds: Annotated[list[str] | None, Query()] = None,
        relation_kinds: Annotated[list[str] | None, Query()] = None,
        min_args: int | None = None,
        max_args: int | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = ApiInsightQuery(
            view=view,
            api=api,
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
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                validate_api_insight(params.view, params.api, params.apis)
                return insight_envelope(
                    view,
                    bundle["mining"].api_insight(
                        params.view,
                        params.api,
                        apis=params.apis,
                        library=params.library,
                        version=params.version,
                        ecosystem=params.ecosystem,
                        limit=params.limit,
                        profile=params.profile,
                        include_ambiguous=params.include_ambiguous,
                        resolve_kinds=params.resolve_kinds,
                        relation_kinds=params.relation_kinds,
                        min_args=params.min_args,
                        max_args=params.max_args,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/pattern-insight", response_model=PatternInsightResult)
    def pattern_insight(
        request: Request,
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
        pattern: Annotated[list[str] | None, Query()] = None,
        containing: Annotated[list[str] | None, Query()] = None,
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
        exclude: Annotated[list[str] | None, Query()] = None,
        file: str | None = None,
        confidence: Annotated[list[str] | None, Query()] = None,
        min_hits: int | None = None,
        category: str | None = None,
        workflow: str | None = None,
        order_by_support: bool | None = None,
        min_calls: int | None = None,
        min_scopes: int | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = PatternInsightQuery(
            view=view,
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
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                validate_pattern_insight(
                    params.view, params.pattern, facet=params.facet, value=params.value
                )
                return insight_envelope(
                    view,
                    bundle["mining"].pattern_insight(
                        params.view,
                        pattern=params.pattern,
                        containing=params.containing,
                        ordered=params.ordered,
                        prefix=params.prefix,
                        api=params.api,
                        value=params.value,
                        library=params.library,
                        version=params.version,
                        ecosystem=params.ecosystem,
                        limit=params.limit,
                        per_file_limit=params.per_file_limit,
                        dedup=params.dedup,
                        profile=params.profile,
                        facet=params.facet,
                        compare_profile=params.compare_profile,
                        min_support=params.min_support,
                        max_support=params.max_support,
                        min_len=params.min_len,
                        max_len=params.max_len,
                        exclude=params.exclude,
                        file=params.file,
                        confidence=params.confidence,
                        min_hits=params.min_hits,
                        category=params.category,
                        workflow=params.workflow,
                        order_by_support=params.order_by_support,
                        min_calls=params.min_calls,
                        min_scopes=params.min_scopes,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/doc-insight", response_model=DocInsightResult)
    def doc_insight(
        request: Request,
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
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = DocInsightQuery(
            view=view,
            library=library,
            version=version,
            ecosystem=ecosystem,
            profile=profile,
            facet=facet,
            api=api,
            pattern=pattern,
            verdict=verdict,
            block_type=block_type,
            document_id=document_id,
            limit=limit,
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                return insight_envelope(
                    view,
                    bundle["doc_insight"].insight(
                        params.library,
                        params.version,
                        view=params.view,
                        ecosystem=params.ecosystem,
                        profile=params.profile,
                        facet=params.facet,
                        api=params.api,
                        pattern=params.pattern,
                        verdict=params.verdict,
                        block_type=params.block_type,
                        document_id=params.document_id,
                        limit=params.limit,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/symbol-insight", response_model=SymbolInsightResult)
    def symbol_insight(
        request: Request,
        view: Literal["detail", "file", "children", "signature", "resolve"],
        api: str | None = None,
        apis: Annotated[list[str] | None, Query()] = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        profile: str | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = SymbolInsightQuery(
            view=view,
            api=api,
            apis=apis,
            library=library,
            version=version,
            ecosystem=ecosystem,
            limit=limit,
            offset=offset,
            profile=profile,
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                validate_symbol_insight(params.view, params.api, params.apis)
                return insight_envelope(
                    view,
                    bundle["mining"].symbol_insight(
                        params.view,
                        params.api,
                        apis=params.apis,
                        library=params.library,
                        version=params.version,
                        ecosystem=params.ecosystem,
                        limit=params.limit,
                        offset=params.offset,
                        profile=params.profile,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/call-insight", response_model=CallInsightResult)
    def call_insight(
        request: Request,
        view: Literal["callee", "caller", "file"],
        api: str | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        include_ambiguous: bool = False,
        resolve_kinds: Annotated[list[str] | None, Query()] = None,
        relation_kinds: Annotated[list[str] | None, Query()] = None,
        min_args: int | None = None,
        max_args: int | None = None,
        profile: str | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = CallInsightQuery(
            view=view,
            api=api,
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
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                require_api(params.view, params.api)
                return insight_envelope(
                    view,
                    bundle["mining"].call_insight(
                        params.view,
                        params.api,
                        library=params.library,
                        version=params.version,
                        ecosystem=params.ecosystem,
                        limit=params.limit,
                        offset=params.offset,
                        include_ambiguous=params.include_ambiguous,
                        resolve_kinds=params.resolve_kinds,
                        relation_kinds=params.relation_kinds,
                        min_args=params.min_args,
                        max_args=params.max_args,
                        profile=params.profile,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/import-insight", response_model=ImportInsightResult)
    def import_insight(
        request: Request,
        view: Literal["importers", "imports"],
        api: str | None = None,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        profile: str | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        params = ImportInsightQuery(
            view=view,
            api=api,
            library=library,
            version=version,
            ecosystem=ecosystem,
            limit=limit,
            offset=offset,
            profile=profile,
        )
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                require_api(params.view, params.api)
                return insight_envelope(
                    view,
                    bundle["mining"].import_insight(
                        params.view,
                        params.api,
                        library=params.library,
                        version=params.version,
                        ecosystem=params.ecosystem,
                        limit=params.limit,
                        offset=params.offset,
                        profile=params.profile,
                        tenant_id=_tenant_of(principal),
                    ),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/mining-health", response_model=MiningHealthResponse)
    def mining_health(
        request: Request,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        profile: str | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                return bundle["mining"].mining_health(
                    library=library,
                    version=version,
                    ecosystem=ecosystem,
                    profile=profile,
                    tenant_id=_tenant_of(principal),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)

    @app.get("/mining-diagnostics", response_model=MiningDiagnosticsRow)
    def mining_diagnostics(
        request: Request,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        profile: str | None = None,
        principal=Depends(_guard),
    ) -> dict[str, Any]:
        _need(principal, "read")
        rc, should_close, est, bundle = _req_bundle(request, principal)
        try:
            try:
                return bundle["mining"].mining_diagnostics(
                    library=library,
                    version=version,
                    ecosystem=ecosystem,
                    profile=profile,
                    tenant_id=_tenant_of(principal),
                )
            except ValueError as exc:
                raise ApiRejection(400, "invalid_argument", str(exc)) from exc
        finally:
            close_rc(rc, should_close)
