"""Web request/response shapes; only parameter validation and result passthrough."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from libref.astminer.models import Confidence
from libref.errors import ALL_CODES as ERROR_CODES
from libref.errors import ErrorCode
from libref.services.graph_query import GraphDirection, GraphMode
from libref.services.infra.jobs import JobKind
from libref.store.graph import GraphEdge, GraphNode

JobStatus = Literal["pending", "running", "done", "failed"]
IsoDateTime = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
KnownErrorCode = ErrorCode
ALL_CODES: tuple[ErrorCode, ...] = ERROR_CODES

IndexRequestStatus = Literal[
    "pending",
    "approved",
    "queued",
    "running",
    "done",
    "failed",
    "rejected",
    "cancelled",
]
ReviewStatus = Literal["pending", "approved", "conflict"]
FeedbackStatus = Literal["open", "acknowledged", "resolved"]
type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)


class SearchQuery(BaseModel):
    query: str = Field(min_length=1)
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int = Field(default=8, ge=1, le=100)
    preset: Literal["precise", "balanced", "thorough"] = "balanced"
    suggest: bool = False
    include_prerelease: bool = False
    block_type: str | None = None
    exclude_deprecated: bool = False
    aligned_only: bool = False


class GraphQuery(BaseModel):
    mode: GraphMode = "neighbors"
    entity: str = Field(min_length=1)
    target: str | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    profile: str | None = None
    direction: GraphDirection = "both"
    depth: int | None = Field(default=None, ge=1, le=5)
    relation_types: list[str] | None = None
    include_ambiguous: bool = False


class GraphResponse(BaseModel):
    mode: str
    seed: GraphNode
    target: GraphNode | None = None
    found: bool = True
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    truncated: bool = False
    library: str | None = None
    version: str | None = None
    profile: str | None = None
    tenant_id: str | None = None
    usage: dict[str, Any] | None = None
    documents: list[GraphNode] = Field(default_factory=list)
    # Human-audit only: present when the request enabled the debug mode.
    debug: dict[str, Any] | None = None


class LibrarySearchQuery(BaseModel):
    query: str = Field(min_length=1)
    ecosystem: str | None = None
    limit: int = Field(default=10, ge=1, le=100)
    include_prerelease: bool = False


class AnswerQuery(BaseModel):
    query: str = Field(min_length=1)
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int = Field(default=5, ge=1, le=50)
    preset: Literal["precise", "balanced", "thorough"] = "balanced"


class ReadQuery(BaseModel):
    url: str = Field(min_length=1)
    mode: Literal["page", "window", "section"] = "page"
    sort_order: int | None = None
    radius: int = Field(default=1, ge=0, le=20)
    source_group_id: str | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None


class ApiInsightQuery(BaseModel):
    view: Literal["usage", "related", "args", "common"]
    api: str | None = None
    apis: list[str] | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    profile: str | None = None
    include_ambiguous: bool = False
    resolve_kinds: list[str] | None = None
    relation_kinds: list[str] | None = None
    min_args: int | None = Field(default=None, ge=0)
    max_args: int | None = Field(default=None, ge=0)


class PatternInsightQuery(BaseModel):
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
    ]
    pattern: list[str] | None = None
    containing: list[str] | None = None
    ordered: bool | None = None
    prefix: str | None = None
    api: str | None = None
    value: str | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    per_file_limit: int | None = Field(default=None, ge=1, le=20)
    dedup: bool | None = None
    profile: str | None = None
    facet: str | None = None
    compare_profile: str | None = None
    min_support: int | None = Field(default=None, ge=0)
    max_support: int | None = Field(default=None, ge=0)
    min_len: int | None = Field(default=None, ge=0)
    max_len: int | None = Field(default=None, ge=0)
    exclude: list[str] | None = None
    file: str | None = None
    confidence: list[str] | None = None
    min_hits: int | None = Field(default=None, ge=0)
    category: str | None = None
    workflow: str | None = None
    order_by_support: bool | None = None
    min_calls: int | None = Field(default=None, ge=0)
    min_scopes: int | None = Field(default=None, ge=0)


class DocInsightQuery(BaseModel):
    view: Literal["features", "links", "coverage", "consistency"]
    library: str
    version: str
    ecosystem: str | None = None
    profile: str | None = None
    facet: str | None = None
    api: str | None = None
    pattern: str | None = None
    verdict: str | None = None
    block_type: str | None = None
    document_id: int | None = Field(default=None, ge=1)
    limit: int = Field(default=50, ge=1, le=500)


class SymbolInsightQuery(BaseModel):
    view: Literal["detail", "file", "children", "signature", "resolve"]
    api: str | None = None
    apis: list[str] | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    profile: str | None = None


class CallInsightQuery(BaseModel):
    view: Literal["callee", "caller", "file"]
    api: str | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    include_ambiguous: bool = False
    resolve_kinds: list[str] | None = None
    relation_kinds: list[str] | None = None
    min_args: int | None = Field(default=None, ge=0)
    max_args: int | None = Field(default=None, ge=0)
    profile: str | None = None


class ImportInsightQuery(BaseModel):
    view: Literal["importers", "imports"]
    api: str | None = None
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    profile: str | None = None


class ReviewQuery(BaseModel):
    action: Literal["list", "approve", "conflict", "reopen"] = "list"
    entity_id: int | None = None
    limit: int = Field(default=50, ge=1, le=500)


class ReviewAction(BaseModel):
    action: Literal["list", "approve", "conflict", "reopen"]
    entity_id: int | None = None
    limit: int = Field(default=50, ge=1, le=500)


class ResolveQuery(BaseModel):
    ecosystem: str | None = None
    name: str = Field(min_length=1)
    version: str | None = None
    target: Literal["docs", "repo"] = "docs"
    include_prerelease: bool = False


class JobQuery(BaseModel):
    job_id: int | None = None
    limit: int = Field(default=20, ge=1, le=200)
    full: bool = False


class ScrapeRequest(BaseModel):
    library: str | None = None
    version: str | None = None
    start_url: str = Field(min_length=1)
    ecosystem: str = "custom"
    max_pages: int | None = None


class IndexRequestCreate(BaseModel):
    kind: Literal["repo", "docs"]
    library: str = Field(min_length=1)
    version: str = Field(
        default="", description="Defaults to the resolved stable version"
    )
    ecosystem: str | None = None
    source: str | None = None
    start_url: str | None = None
    max_pages: int | None = Field(default=None, ge=1)
    prefilter: bool = False
    scope: dict[str, JsonValue] | None = None
    update: bool = False
    fresh: bool = False
    include_prerelease: bool = False
    subdir: str | None = None
    only_files: list[str] | None = None
    exclude_patterns: list[str] | None = None
    max_files: int | None = Field(default=None, ge=1)
    source_role: str | None = None
    target_filter: dict[str, JsonValue] | None = None


class IndexRequestReject(BaseModel):
    reason: str = Field(min_length=1)


class DocProbeRequest(BaseModel):
    start_url: str = Field(min_length=1)
    scope: dict[str, JsonValue] | None = None
    sample_limit: int | None = Field(default=None, ge=1, le=100)
    fetch_sample_limit: int | None = Field(default=None, ge=0, le=100)
    max_pages: int | None = Field(default=None, ge=1)
    prefilter: bool = False


class RepoProbeRequest(BaseModel):
    source: str = Field(min_length=1)
    subdir: str | None = None
    max_files: int | None = Field(default=None, ge=1)
    sample_limit: int | None = Field(default=None, ge=1, le=100)
    only_files: list[str] | None = None
    exclude_patterns: list[str] | None = None
    tree_depth: int | None = Field(default=None, ge=1, le=10)
    samples_per_dir: int | None = Field(default=None, ge=1, le=50)
    target_symbols: list[str] | None = None


class LinkStatsQuery(BaseModel):
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    limit: int | None = Field(default=None, ge=1, le=500)
    url: str | None = None


class ContractModel(BaseModel):
    """Response base: known fields are the wire contract; extras are dropped."""

    model_config = ConfigDict(extra="ignore")


class QuotaErrorDetail(BaseModel):
    error: KnownErrorCode
    resource: str
    reset_at: IsoDateTime


class ErrorResponse(BaseModel):
    error: KnownErrorCode
    detail: str | QuotaErrorDetail
    request_id: str = ""
    resource: str | None = None
    reset_at: IsoDateTime | None = None


class ValidationErrorModel(BaseModel):
    loc: list[str | int]
    msg: str
    type: str
    input: JsonValue | None = None
    ctx: dict[str, JsonValue] | None = None


class ApiValidationError(BaseModel):
    detail: list[ValidationErrorModel]


class HealthResponse(ContractModel):
    ok: bool
    fingerprint: str


def envelope(items: list[dict[str, Any]], *, degraded: bool = False) -> dict[str, Any]:
    return {"items": items, "degraded": degraded, "count": len(items)}


class FeedbackCreate(BaseModel):
    entity_type: str = Field(default="call_instance", min_length=1)
    entity_id: int = Field(default=0, ge=0)
    kind: str = Field(default="general", min_length=1)
    body: str = Field(min_length=1)


class FeedbackResolve(BaseModel):
    pass


class MineJobParams(ContractModel):
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    minsup: int | None = Field(default=None, ge=1)
    topn: int | None = Field(default=None, ge=1)
    maxlen: int | None = Field(default=None, ge=1)
    minlen: int | None = Field(default=None, ge=1)
    include_ambiguous: bool = False
    cluster_threshold: float | None = None
    cluster_min_size: int | None = Field(default=None, ge=1)
    resolve_kinds: list[str] | None = None
    min_args: int | None = Field(default=None, ge=0)
    max_args: int | None = Field(default=None, ge=0)
    profile: str | None = None
    source_roles: list[str] | None = None
    macro_policy: str | None = None


class InduceJobParams(ContractModel):
    library: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    topn: int | None = Field(default=None, ge=1)
    include_ambiguous: bool = False
    profile: str | None = None
    macro_policy: str | None = None


class MineJobCreate(ContractModel):
    kind: Literal["mine_patterns"]
    params: MineJobParams


class InduceJobCreate(ContractModel):
    kind: Literal["induce_labels"]
    params: InduceJobParams


JobCreate = Annotated[MineJobCreate | InduceJobCreate, Field(discriminator="kind")]


class KeyCreate(BaseModel):
    name: str = Field(min_length=1)
    kind: str = Field(default="human")
    tenant_id: str = Field(default="default", min_length=1)
    # developer/kb_admin/sys_admin are mutually exclusive on one principal, and
    # every role must be one the caller already holds (platform role exempt).
    roles: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)
    expires_at: IsoDateTime | None = None


class KeyAttach(BaseModel):
    scopes: list[str] = Field(default_factory=list)
    expires_at: IsoDateTime | None = None


class QuotaPolicyUpsert(BaseModel):
    resource: str = Field(min_length=1)
    limit_value: int = Field(ge=0)
    window_type: Literal["hour", "day", "month"] = "hour"
    # Empty tenant falls back to the caller's writable tenant.
    tenant_id: str = ""
    principal_id: int | None = Field(default=None, ge=1)


class Envelope[ItemT](ContractModel):
    items: list[ItemT]
    degraded: bool
    count: int


class SearchItem(ContractModel):
    id: int
    url: str
    score: float
    snippet: str
    title: str | None
    path: str | None
    library: str | None
    version: str | None
    source_group_id: str
    chunk_id: str
    page_id: int | None
    sort_order: int | None


class SearchResponse(Envelope[SearchItem]):
    reasons: list[str] = Field(default_factory=list)
    answerable: bool = True
    answerability: float = 0.0
    cross_lingual: bool = False
    suggestions: list[DiscoveryCandidate] = Field(default_factory=list)
    suggest_error: str | None = None
    # Human-audit only: present when the request enabled the debug mode.
    debug: dict[str, Any] | None = None


class AnswerCitation(ContractModel):
    url: str
    title: str | None
    id: int
    library: str | None
    version: str | None
    source_group_id: str
    chunk_id: str
    page_id: int | None
    sort_order: int | None


class AnswerResponse(ContractModel):
    answer: str
    citations: list[AnswerCitation]
    degraded: bool
    reasons: list[str]
    model: str
    confidence: Literal["high", "low"]
    cited_ids: list[int]
    # Human-audit only: present when the request enabled the debug mode.
    debug: dict[str, Any] | None = None


class ChunkLocator(ContractModel):
    chunk_id: str = ""
    span_kind: str = "document_range"
    chunk_index: int = 0
    total_chunks: int = 1
    length: int = 0
    id: int | None = None
    url: str | None = None
    sort_order: int | None = None


class ReadResponse(ContractModel):
    url: str = ""
    content: str = ""
    library: str | None = None
    version: str | None = None
    title: str | None = None
    path: str | None = None
    source_group_id: str | None = None
    center: int | None = None
    radius: int | None = None
    chunks: int = 0
    chunk_details: list[ChunkLocator] = Field(default_factory=list)
    docs: list[ChunkLocator] = Field(default_factory=list)


class PageRow(ContractModel):
    """One stored page URL under a library version."""

    id: int
    url: str
    title: str | None
    chunks: int


class PageList(ContractModel):
    """Page inventory envelope: the reader is URL-addressed, this lists the URLs."""

    library: str
    version: str
    total: int
    limit: int
    offset: int
    items: list[PageRow]


class PrincipalResponse(ContractModel):
    id: int | None
    name: str
    kind: str
    tenant_id: str
    roles: list[str]
    scopes: list[str]


class MetricsResponse(ContractModel):
    uptime_seconds: int
    duration_ms_p50: int | None = None
    duration_ms_p95: int | None = None
    counters: dict[str, int] = Field(default_factory=dict)


class LibraryRow(ContractModel):
    id: int
    ecosystem: str
    name: str
    description: str | None
    homepage: str | None
    docs_url: str | None
    repo_url: str | None
    resolved_from: str | None
    resolved_at: IsoDateTime | None
    versions: int


class VersionRow(ContractModel):
    id: int
    version: str
    registry_confirmed: bool
    prerelease: bool
    created_at: IsoDateTime | None
    ecosystem: str
    pages: int


class LibraryResponse(Envelope[LibraryRow]):
    kind: Literal["libraries"]


class VersionResponse(Envelope[VersionRow]):
    kind: Literal["versions"]


class ReviewItem(ContractModel):
    entity_id: int
    status: ReviewStatus
    updated_at: IsoDateTime | None
    callee: str | None
    caller_file: str | None
    caller: str | None
    confidence: Confidence | None
    args: JsonValue
    line_start: int | None
    line_end: int | None


class ReviewResponse(Envelope[ReviewItem]):
    pass


class OkResponse(ContractModel):
    ok: bool


class OkIdResponse(ContractModel):
    id: int
    ok: bool


class IndexRequestParams(ContractModel):
    kind: Literal["repo", "docs"] | None = None
    library: str = ""
    version: str = ""
    ecosystem: str | None = None
    source: str | None = None
    start_url: str | None = None
    max_pages: int | None = None
    prefilter: bool = False
    scope: dict[str, JsonValue] | None = None
    update: bool = False
    fresh: bool = False
    include_prerelease: bool = False
    subdir: str | None = None
    only_files: list[str] | None = None
    exclude_patterns: list[str] | None = None
    max_files: int | None = None
    source_role: str | None = None
    target_filter: dict[str, JsonValue] | None = None
    resolved_from: str | None = None
    registry_confirmed: bool | None = None
    index_request_id: int | None = None


class IndexRequestItem(ContractModel):
    id: int
    tenant_id: str
    principal_id: int | None
    requester: str
    kind: Literal["repo", "docs"]
    target: str
    source: str
    params: IndexRequestParams
    status: IndexRequestStatus
    dedupe_key: str
    approved_by: int | None
    reject_reason: str
    job_id: int | None
    error: str
    created_at: IsoDateTime
    updated_at: IsoDateTime


class IndexRequestResponse(Envelope[IndexRequestItem]):
    pass


class DiscoveryCandidate(ContractModel):
    ecosystem: str
    name: str
    version: str
    description: str
    docs_url: str | None
    candidates: list[str]
    homepage: str | None
    repo_url: str | None
    popularity: float
    updated: str
    exact: bool
    rank: int
    source: str


class DiscoveryResponse(Envelope[DiscoveryCandidate]):
    pass


class ApiRankRow(ContractModel):
    api: str
    calls: int
    scopes: int


class ApiArgRow(ContractModel):
    args: JsonValue
    count: int
    facet: str | None = None
    facet_calls: int | None = None
    facet_scopes: int | None = None


class PatternRow(ContractModel):
    pattern: list[str]
    support: int
    weighted_support: float | None = None


class EvidenceCall(ContractModel):
    callee: str
    args: JsonValue
    line_start: int | None
    line_end: int | None
    confidence: Confidence | None
    resolve_kind: str | None
    callee_signature: str | None = None
    callee_params: list[JsonValue] | None = None
    callee_return_type: str | None = None


class EvidenceRow(ContractModel):
    library: str
    version: str
    caller_file: str
    caller: str | None
    calls: list[EvidenceCall]
    matched: list[int]
    rendered: str
    snippet: JsonValue | None = None
    caller_signature: str | None = None
    caller_params: list[JsonValue] | None = None


class FeatureNodeRow(ContractModel):
    path: str
    kind: str
    calls: int
    scopes: int


class ClusterRow(ContractModel):
    members: list[str]
    size: int
    representative: str | None


class PatternHealthRow(ContractModel):
    patterns: int
    total_support: int
    reusability: float
    diversity: float
    clusters: int
    resolve_kinds: dict[str, int]
    confidence: dict[str, int]
    unresolved_rate: float
    caller_link_rate: float
    signature_missing_rate: float
    facet_counts: dict[str, int] | None = None


class MiningDiagnosticsRow(ContractModel):
    """Mining quality diagnostics shared by the health and pattern views."""

    resolve_kinds: dict[str, int] = Field(default_factory=dict)
    confidence: dict[str, int] = Field(default_factory=dict)
    unresolved_rate: float = 0.0
    caller_link_rate: float = 0.0
    signature_missing_rate: float = 0.0
    caller_edges: dict[str, JsonValue] | None = None
    target_status: dict[str, int] = Field(default_factory=dict)
    prefix_candidate_rate: float = 0.0
    relations: dict[str, int] | None = None
    macro_coverage: dict[str, JsonValue] = Field(default_factory=dict)
    parse_rates: dict[str, JsonValue] = Field(default_factory=dict)
    probe_consistency: dict[str, JsonValue] = Field(default_factory=dict)
    facet_counts: dict[str, int] = Field(default_factory=dict)
    mining_input: dict[str, JsonValue] = Field(default_factory=dict)


class PatternLabelRow(ContractModel):
    pattern: list[str]
    pattern_hash: str
    model: str | None
    prompt_version: str | None
    name: str | None
    summary: str | None
    category_path: list[str]
    workflow: str | None
    related_apis: list[str]


class PatternSnippetRow(ContractModel):
    caller_file: str | None
    caller: str | None
    snippet: JsonValue | None
    rendered: str | None


class FacetRow(ContractModel):
    facet: str
    value: str
    calls: int
    scopes: int


class FacetMetricsRow(ContractModel):
    facet: str
    value: str
    calls: int
    scopes: int
    coverage: float | None = None
    concentration: float | None = None
    lift: float | None = None


class FeatureSummaryRow(ContractModel):
    facets: dict[str, JsonValue]
    patterns: int
    total_support: int
    reusability: float
    diversity: float


class ClusterLabelRow(ContractModel):
    cluster_key: str
    members: list[str]
    model: str | None
    prompt_version: str | None
    name: str | None
    summary: str | None
    category_path: list[str]
    workflow: str | None
    related_apis: list[str]
    source_note: str | None


class DriftRow(ContractModel):
    kind: str
    pattern: list[str] | None = None
    facet: str | None = None
    value: str | None = None
    support_before: int | None = None
    support_after: int | None = None
    calls_before: int | None = None
    calls_after: int | None = None
    delta: int | None = None


class SymbolRow(ContractModel):
    qualified_name: str
    kind: str
    signature: str
    params: list[JsonValue]
    bases: list[JsonValue]
    file: str
    line_start: int
    line_end: int
    param_types: list[JsonValue]
    return_type: str
    has_doc: bool


class SignatureRow(ContractModel):
    api: str
    kind: str
    signature: str
    params: list[JsonValue] | None = None
    return_type: str | None = None
    short: str


class CallRow(ContractModel):
    callee: str
    caller: str | None
    caller_file: str
    line_start: int
    line_end: int
    confidence: Confidence
    resolve_kind: str
    receiver: str | None
    func: str
    args: JsonValue
    argument_count: int
    callee_entity_id: int | None
    caller_entity_id: int | None


class ImportEdgeRow(ContractModel):
    importer_file: str
    alias: str
    target: str
    kind: str


class InsightEnvelope[ItemT, ViewT: str](Envelope[ItemT]):
    view: ViewT


class ApiRankInsightResponse(
    InsightEnvelope[ApiRankRow, Literal["usage", "related", "common"]]
): ...


class ApiArgInsightResponse(InsightEnvelope[ApiArgRow, Literal["args"]]): ...


class PatternListInsightResponse(InsightEnvelope[PatternRow, Literal["patterns"]]): ...


class PatternEvidenceInsightResponse(
    InsightEnvelope[EvidenceRow, Literal["evidence"]]
): ...


class PatternTreeInsightResponse(InsightEnvelope[FeatureNodeRow, Literal["tree"]]): ...


class PatternClusterInsightResponse(
    InsightEnvelope[ClusterRow, Literal["clusters"]]
): ...


class PatternHealthInsightResponse(
    InsightEnvelope[PatternHealthRow, Literal["health"]]
): ...


class PatternDiagnosticsInsightResponse(
    InsightEnvelope[MiningDiagnosticsRow, Literal["diagnostics"]]
): ...


class PatternLabelInsightResponse(
    InsightEnvelope[PatternLabelRow, Literal["labels"]]
): ...


class PatternSnippetInsightResponse(
    InsightEnvelope[PatternSnippetRow, Literal["snippets"]]
): ...


class PatternFacetInsightResponse(InsightEnvelope[FacetRow, Literal["facets"]]): ...


class PatternFacetMetricsInsightResponse(
    InsightEnvelope[FacetMetricsRow, Literal["facet_metrics"]]
): ...


class PatternFeatureSummaryInsightResponse(
    InsightEnvelope[FeatureSummaryRow, Literal["feature_summary"]]
): ...


class PatternClusterLabelInsightResponse(
    InsightEnvelope[ClusterLabelRow, Literal["cluster_labels"]]
): ...


class PatternDriftInsightResponse(InsightEnvelope[DriftRow, Literal["drift"]]): ...


class DocInsightResponse(
    InsightEnvelope[
        dict[str, JsonValue], Literal["features", "links", "coverage", "consistency"]
    ]
): ...


class SymbolInsightResponse(
    InsightEnvelope[SymbolRow, Literal["detail", "file", "children"]]
): ...


class SignatureInsightResponse(InsightEnvelope[SignatureRow, Literal["signature"]]): ...


class CallInsightResponse(
    InsightEnvelope[CallRow, Literal["callee", "caller", "file"]]
): ...


class ImportInsightResponse(
    InsightEnvelope[ImportEdgeRow, Literal["importers", "imports"]]
): ...


ApiInsightResult = ApiRankInsightResponse | ApiArgInsightResponse
PatternInsightResult = (
    PatternListInsightResponse
    | PatternEvidenceInsightResponse
    | PatternTreeInsightResponse
    | PatternClusterInsightResponse
    | PatternHealthInsightResponse
    | PatternDiagnosticsInsightResponse
    | PatternLabelInsightResponse
    | PatternSnippetInsightResponse
    | PatternFacetInsightResponse
    | PatternFacetMetricsInsightResponse
    | PatternFeatureSummaryInsightResponse
    | PatternClusterLabelInsightResponse
    | PatternDriftInsightResponse
)
SymbolInsightResult = SymbolInsightResponse | SignatureInsightResponse
DocInsightResult = DocInsightResponse
CallInsightResult = CallInsightResponse
ImportInsightResult = ImportInsightResponse


def insight_envelope(view: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"view": view, **envelope(items)}


class PrefixGroup(ContractModel):
    prefix: str
    count: int


class SampleFetch(ContractModel):
    url: str
    status: int | None
    content_type: str
    title: str
    error: str
    outlink_total: int
    outlink_external: int
    external_domains: list[str]
    head_truncated: bool


class PageCodeStats(ContractModel):
    url: str
    blocks: int = 0
    languages: dict[str, int] = {}
    parsable: bool = False
    usage_marked: bool = False
    over_budget: bool = False


class DocProbeResponse(ContractModel):
    start_url: str
    source: str
    total_discovered: int
    accepted: int
    rejected: int
    truncated: bool
    failed: bool
    cross_site: int
    max_pages: int | None
    budget_exceeded: bool
    follow_links: bool
    follow_expansion_unknown: bool
    prefix_groups: list[PrefixGroup]
    samples: list[str]
    sample_details: list[SampleFetch]
    errors: dict[str, str]
    code_stats: list[PageCodeStats] = []
    language_distribution: dict[str, int] = {}
    usage_marked_pages: list[str] = []
    code_budget_hint: str = ""


class RepoProbeDir(ContractModel):
    directory: str
    files: int


class RepoProbeSuffix(ContractModel):
    suffix: str
    count: int


class RepoProbeCandidateFile(ContractModel):
    path: str
    language: str = "unknown"
    role: str = ""


class RepoProbeExampleDir(ContractModel):
    directory: str
    files: int = 0
    rule: str = ""


class RepoProbeDocRef(ContractModel):
    doc: str
    refs: list[str] = []


class RepoProbeCandidateLanguage(ContractModel):
    language: str
    files: int = 0


class RepoProbeRoleCandidate(ContractModel):
    file: str
    role: str
    sources: list[str] = []
    evidence: list[str] = []


class RepoProbeSamples(ContractModel):
    directory: str
    files: list[str]


class ManifestDependency(ContractModel):
    ecosystem: str
    name: str
    req: str


class RepoProbeResponse(ContractModel):
    source: str
    root_kind: str
    total_candidates: int
    effective_files: int
    skipped: int
    oversized: int
    truncated: bool
    source_note: str
    sizes_known: bool
    subdir: str | None
    only_files: list[str] | None
    unmatched_only_files: list[str]
    exclude_patterns: list[str] | None
    tree_depth: int
    dir_tree: list[RepoProbeDir]
    tree_truncated: bool
    samples_per_dir: int | None
    dir_samples: list[RepoProbeSamples]
    suffix_groups: list[RepoProbeSuffix]
    top_dirs: list[RepoProbeDir]
    samples: list[str]
    manifest_deps: list[ManifestDependency]
    candidate_dirs: list[RepoProbeDir] = []
    candidate_languages: list[RepoProbeCandidateLanguage] = []
    candidate_files: list[RepoProbeCandidateFile] = []
    example_candidate_dirs: list[RepoProbeExampleDir] = []
    doc_references: list[RepoProbeDocRef] = []
    target_file_hits: dict[str, int] = {}
    target_call_hits: dict[str, int] = {}
    test_fixture_markers: list[str] = []
    generated_file_markers: list[str] = []
    role_candidates: list[RepoProbeRoleCandidate] = []


class ProbeRegisterRepoRequest(ContractModel):
    library: str = Field(min_length=1)
    version: str = Field(min_length=1)
    source: str = Field(min_length=1)
    commit_sha: str = ""
    ecosystem: str | None = None
    subdir: str | None = None
    only_files: list[str] | None = None
    exclude_patterns: list[str] | None = None
    source_role: str = "reference_project"
    target_prefixes: list[str] | None = None
    target_names: list[str] | None = None
    declared_library_version: str | None = None
    version_required: bool = False
    limits: dict[str, JsonValue] | None = None
    weight: float | None = None


class ProbeRegisterDocRequest(ContractModel):
    library: str = Field(min_length=1)
    version: str = Field(min_length=1)
    start_url: str = Field(min_length=1)
    ecosystem: str | None = None
    pages: list[str] | None = None
    max_pages: int | None = Field(default=None, ge=1)
    scope: dict[str, JsonValue] | None = None
    code_rules: dict[str, JsonValue] | None = None
    source_role: str = "doc_snippet"
    target_prefixes: list[str] | None = None
    target_names: list[str] | None = None
    limits: dict[str, JsonValue] | None = None
    weight: float | None = None


class ProbeRegisterResponse(ContractModel):
    source_id: int
    source_key: str
    version_id: int
    source_url: str
    commit_sha: str = ""


class JobSummary(ContractModel):
    id: int
    kind: JobKind
    status: JobStatus
    finished_at: IsoDateTime | None
    error: str | None


class JobListResponse(ContractModel):
    jobs: list[JobSummary]


class JobDetailBase(ContractModel):
    id: int
    status: JobStatus
    error: str | None
    result: JsonValue | None = None
    finished_at: IsoDateTime | None


class MineJobDetail(JobDetailBase):
    kind: Literal["mine_patterns"]
    params: MineJobParams


class InduceJobDetail(JobDetailBase):
    kind: Literal["induce_labels"]
    params: InduceJobParams


class IndexJobDetail(JobDetailBase):
    kind: Literal["scrape_docs", "index_repo"]
    params: IndexRequestParams


JobDetail = Annotated[
    MineJobDetail | InduceJobDetail | IndexJobDetail,
    Field(discriminator="kind"),
]


class ResolutionResponse(ContractModel):
    ecosystem: str
    name: str
    requested_version: str | None
    version: str
    registry_confirmed: bool
    docs_url: str | None
    candidates: list[str]
    homepage: str | None
    repo_url: str | None
    source: str


class DependencyRow(ContractModel):
    ecosystem: str
    name: str
    req: str
    source_file: str


class DependencyResponse(Envelope[DependencyRow]):
    pass


class TopLink(ContractModel):
    url: str
    inlinks: int


class PageLinkStats(ContractModel):
    kind: Literal["page"]
    url: str
    outlinks: int
    outlink_external: int
    inlinks: int
    inlink_sources: list[str]


class VersionLinkSummary(ContractModel):
    library: str
    version: str
    pages_with_edges: int
    edges: int
    internal_edges: int
    external_edges: int
    structure_edges: int


class VersionLinkStats(ContractModel):
    kind: Literal["version"]
    summary: VersionLinkSummary
    items: list[TopLink]


class MiningHealthResponse(ContractModel):
    patterns: int
    total_support: int
    reusability: float
    diversity: float
    clusters: int


class ReadyResponse(ContractModel):
    ok: bool
    checks: dict[str, str]
    fingerprint: str
    generation: int


class FeedbackItem(ContractModel):
    id: int
    tenant_id: str
    principal_id: int | None
    entity_type: str
    entity_id: int
    kind: str
    body: str
    status: FeedbackStatus
    created_at: IsoDateTime
    resolved_by: int | None
    resolved_at: IsoDateTime | None


class FeedbackResponse(Envelope[FeedbackItem]):
    pass


class ApiKeyRow(ContractModel):
    id: int
    principal_id: int | None
    key_prefix: str
    scopes: list[str]
    expires_at: IsoDateTime | None
    revoked_at: IsoDateTime | None
    last_used_at: IsoDateTime | None
    created_at: IsoDateTime | None


class ApiKeyResponse(Envelope[ApiKeyRow]):
    pass


class PrincipalSummary(ContractModel):
    id: int
    tenant_id: str
    kind: str
    name: str
    status: str
    roles: list[str]
    scopes: list[str]
    conflicting: list[list[str]]


class PrincipalListResponse(Envelope[PrincipalSummary]):
    pass


class IssuedKey(ContractModel):
    id: int
    key: str
    prefix: str


class RevokedKeys(ContractModel):
    ok: bool
    revoked: int


class QuotaPolicy(ContractModel):
    tenant_id: str
    principal_id: int | None
    resource: str
    limit_value: int
    window_type: Literal["hour", "day", "month"]
    updated_at: IsoDateTime


class QuotaPolicyResponse(Envelope[QuotaPolicy]):
    pass


class ConfigRefreshResponse(ContractModel):
    ok: bool
    old_fingerprint: str
    fingerprint: str


class ConfigViewResponse(ContractModel):
    fingerprint: str
    generation: int
    values: dict[str, JsonValue]
    sources: dict[str, str]
    sections: dict[str, list[str]]
    writable_fields: list[str]


class ConfigUpdateRequest(BaseModel):
    # Only the frontend-writable runtime toggles; unknown keys are rejected.
    model_config = ConfigDict(extra="forbid")

    chat_enabled: bool | None = None
    rerank_enabled: bool | None = None
    discovery_enabled: bool | None = None
    discovery_offline: bool | None = None
    registry_offline: bool | None = None
    registry_mirror: str | None = Field(default=None, min_length=1)
    usage_mining_enabled: bool | None = None
    doc_code_mining_enabled: bool | None = None
    snapshot_enabled: bool | None = None
    retrieval_debug: bool | None = None
    quota_enabled: bool | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    chat_enable_thinking: bool | None = None
    render_js_default: bool | None = None
    follow_links_default: bool | None = None
    embedding_api_base: str | None = Field(default=None, min_length=1)
    chat_api_base: str | None = Field(default=None, min_length=1)
    chat_model: str | None = Field(default=None, min_length=1)
    rerank_model: str | None = Field(default=None, min_length=1)
    github_api_base: str | None = Field(default=None, min_length=1)
    web_search_url: str | None = Field(default=None, min_length=1)
    http_proxy: str | None = None
    no_proxy: str | None = None
    registry_bases: dict[str, str] | None = None
    registry_search_bases: dict[str, str] | None = None
    mcp_enabled_tools: list[str] | None = None
    mcp_disabled_tools: list[str] | None = None
