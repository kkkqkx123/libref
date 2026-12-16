// Seed data for the in-memory mock store.
// The store copies these values at startup, so every mutation performed through
// the mock API is discarded on reload. Shapes follow the OpenAPI schema.
// Row collections carry preview-only scope tags (underscore-prefixed) so the
// handlers can filter by library/version/ecosystem/profile exactly like the
// backend filters by version; tags are stripped before rows leave the mock.
// Entity numbering keeps the backend namespaces apart: symbol entities
// (api_entities ids), call instances, pages and chunk documents each own a
// distinct range and never share numbers across namespaces.
import type { components } from '../api/schema';

type LibraryRow = components['schemas']['LibraryRow'];
type VersionRow = components['schemas']['VersionRow'];
type PageRow = components['schemas']['PageRow'];
type SearchItem = components['schemas']['SearchItem'];
type ApiRankRow = components['schemas']['ApiRankRow'];
type ApiArgRow = components['schemas']['ApiArgRow'];
type CallRow = components['schemas']['CallRow'];
type SymbolRow = components['schemas']['SymbolRow'];
type ImportEdgeRow = components['schemas']['ImportEdgeRow'];
type PatternRow = components['schemas']['PatternRow'];
type EvidenceRow = components['schemas']['EvidenceRow'];
type FeatureNodeRow = components['schemas']['FeatureNodeRow'];
type ClusterRow = components['schemas']['ClusterRow'];
type PatternLabelRow = components['schemas']['PatternLabelRow'];
type ClusterLabelRow = components['schemas']['ClusterLabelRow'];
type DriftRow = components['schemas']['DriftRow'];
type ReviewItem = components['schemas']['ReviewItem'];
type FeedbackItem = components['schemas']['FeedbackItem'];
type IndexRequestItem = components['schemas']['IndexRequestItem'];
type PrincipalSummary = components['schemas']['PrincipalSummary'];
type PrincipalResponse = components['schemas']['PrincipalResponse'];
type ApiKeyRow = components['schemas']['ApiKeyRow'];
type QuotaPolicy = components['schemas']['QuotaPolicy'];
type GraphNode = components['schemas']['GraphNode'];
type GraphEdge = components['schemas']['GraphEdge'];
type DiscoveryCandidate = components['schemas']['DiscoveryCandidate'];
type DependencyRow = components['schemas']['DependencyRow'];
type JsonValue = components['schemas']['JsonValue-Output'];

export interface ScopeTag {
  _library: string;
  _version: string;
  _ecosystem: string;
  _profile: string;
}

export type Tagged<T> = T & ScopeTag;

export interface SearchItemSeed extends SearchItem {
  _ecosystem: string;
  _blockType: string;
  _deprecated: boolean;
  _aligned: boolean;
}

export interface ApiArgSeed extends ApiArgRow {
  _api: string;
}

export interface CallSeed extends CallRow {
  _relationKind: string;
}

export interface SymbolSeed extends SymbolRow {
  _entityId: number;
}

export interface EvidenceSeed extends EvidenceRow {
  _pattern: string[];
}

export type DocInsightRowSeed = Record<string, JsonValue | string | number | string[] | Record<string, JsonValue>> & ScopeTag;

export interface MutableJob {
  id: number;
  kind: 'mine_patterns' | 'induce_labels' | 'scrape_docs' | 'index_repo';
  status: 'pending' | 'running' | 'done' | 'failed';
  error: string | null;
  finished_at: string | null;
  params: Record<string, unknown>;
  result?: unknown;
  polls?: number;
}

export interface SourceSeed {
  source_id: number;
  source_key: string;
  version_id: number;
  source_url: string;
  commit_sha: string;
  library: string;
  version: string;
  ecosystem: string;
  kind: 'docs' | 'repo';
}

export interface Seed {
  fingerprint: string;
  libraries: LibraryRow[];
  versions: Record<string, VersionRow[]>;
  pages: Record<string, PageRow[]>;
  pageGroups: Record<string, string>;
  searchItems: SearchItemSeed[];
  apiRanks: Array<Tagged<ApiRankRow>>;
  apiArgs: Array<Tagged<ApiArgSeed>>;
  callRows: Array<Tagged<CallSeed>>;
  symbolRows: Array<Tagged<SymbolSeed>>;
  importRows: Array<Tagged<ImportEdgeRow>>;
  patternRows: Array<Tagged<PatternRow>>;
  evidenceRows: Array<Tagged<EvidenceSeed>>;
  treeRows: Array<Tagged<FeatureNodeRow>>;
  clusterRows: Array<Tagged<ClusterRow>>;
  labelRows: Array<Tagged<PatternLabelRow>>;
  clusterLabelRows: Array<Tagged<ClusterLabelRow>>;
  driftRows: Array<Tagged<DriftRow>>;
  docInsight: {
    features: DocInsightRowSeed[];
    links: DocInsightRowSeed[];
    coverage: DocInsightRowSeed[];
    consistency: DocInsightRowSeed[];
  };
  graphNodes: Array<Tagged<GraphNode>>;
  graphEdges: Array<Tagged<GraphEdge>>;
  candidates: DiscoveryCandidate[];
  dependencies: Record<string, DependencyRow[]>;
  review: ReviewItem[];
  feedback: FeedbackItem[];
  jobs: MutableJob[];
  indexRequests: IndexRequestItem[];
  principals: PrincipalSummary[];
  devPrincipal: PrincipalResponse;
  enforcedPrincipal: PrincipalResponse;
  previewIdentities: PrincipalResponse[];
  keys: ApiKeyRow[];
  quotas: QuotaPolicy[];
  configValues: Record<string, unknown>;
  sources: SourceSeed[];
  nextIds: {
    job: number;
    request: number;
    feedback: number;
    key: number;
    source: number;
    principal: number;
    library: number;
    version: number;
  };
}

const AT = '2026-06-01T00:00:00Z';

function tag(library: string, version: string, ecosystem: string, profile = 'usage'): ScopeTag {
  return { _library: library, _version: version, _ecosystem: ecosystem, _profile: profile };
}

const HTTPX = tag('httpx', '0.28.1', 'pypi');
const FASTAPI = tag('fastapi', '0.115.0', 'pypi');

/** Chunk documents of a page own ids pageId*10+1 .. pageId*10+chunks. */
export function chunkDocumentId(pageId: number, index: number): number {
  return pageId * 10 + index + 1;
}

/** Deterministic short digest used as the preview dedupe key. */
export function dedupeKey(raw: string): string {
  let h1 = 0xdeadbeef;
  let h2 = 0x41c6ce57;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return `${(h2 >>> 0).toString(16).padStart(8, '0')}${(h1 >>> 0).toString(16).padStart(8, '0')}`;
}

export function createSeed(): Seed {
  const scanners = {
    external: ['read', 'index:request'] as string[],
    developer: ['read', 'feedback:write', 'feedback:read:own', 'index:request'] as string[],
    kbAdmin: [
      'read', 'review:read', 'review:write', 'feedback:read', 'feedback:resolve',
      'index:request', 'index:approve',
    ] as string[],
    sysAdmin: [
      'read', 'ingest:write', 'jobs:write', 'admin:keys', 'admin:config',
      'index:request', 'index:approve',
    ] as string[],
    platformAdmin: [
      'read', 'feedback:write', 'review:read', 'review:write', 'feedback:read',
      'feedback:resolve', 'index:request', 'index:approve', 'ingest:write',
      'jobs:write', 'admin:keys', 'admin:config', 'platform:admin',
    ] as string[],
  };
  return {
    fingerprint: 'mock-fingerprint-1',
    configValues: {
      chat_enabled: false,
      rerank_enabled: false,
      discovery_enabled: true,
      discovery_offline: false,
      registry_offline: false,
      registry_mirror: 'default',
      usage_mining_enabled: true,
      doc_code_mining_enabled: true,
      snapshot_enabled: false,
      retrieval_debug: false,
      quota_enabled: false,
      log_level: 'WARNING',
      chat_enable_thinking: false,
      render_js_default: false,
      follow_links_default: false,
      embedding_api_base: 'https://api.siliconflow.cn/v1',
      chat_api_base: 'https://api.siliconflow.cn/v1',
      chat_model: 'Qwen/Qwen3.5-4B',
      rerank_model: 'BAAI/bge-reranker-v2-m3',
      github_api_base: 'https://api.github.com',
      web_search_url: 'https://html.duckduckgo.com/html/',
      http_proxy: null,
      no_proxy: null,
      registry_bases: {},
      registry_search_bases: {},
      mcp_enabled_tools: null,
      mcp_disabled_tools: [],
      embedding_api_key: '',
      embedding_model: 'BAAI/bge-m3',
      vector_backend: 'simvec',
      web_port: 8001,
    },
    libraries: [
      {
        id: 1,
        ecosystem: 'pypi',
        name: 'httpx',
        description: 'A next generation HTTP client.',
        homepage: 'https://www.python-httpx.org/',
        docs_url: 'https://www.python-httpx.org/',
        repo_url: 'https://github.com/encode/httpx',
        resolved_from: 'registry',
        resolved_at: AT,
        versions: 2,
      },
      {
        id: 2,
        ecosystem: 'pypi',
        name: 'fastapi',
        description: 'Modern web framework for building APIs.',
        homepage: 'https://fastapi.tiangolo.com/',
        docs_url: 'https://fastapi.tiangolo.com/',
        repo_url: 'https://github.com/fastapi/fastapi',
        resolved_from: 'registry',
        resolved_at: AT,
        versions: 2,
      },
      {
        id: 3,
        ecosystem: 'pypi',
        name: 'semver',
        description: 'Python helper for semantic versioning.',
        homepage: 'https://pypi.org/project/semver/',
        docs_url: 'https://pypi.org/project/semver/',
        repo_url: 'https://github.com/python-semver/python-semver',
        resolved_from: 'registry',
        resolved_at: AT,
        versions: 1,
      },
      {
        id: 4,
        ecosystem: 'npm',
        name: 'semver',
        description: 'The semver parser for npm.',
        homepage: 'https://www.npmjs.com/package/semver',
        docs_url: 'https://github.com/npm/node-semver#readme',
        repo_url: 'https://github.com/npm/node-semver',
        resolved_from: 'registry',
        resolved_at: AT,
        versions: 1,
      },
      {
        id: 5,
        ecosystem: 'pypi',
        name: 'demo-prerelease',
        description: 'Preview-only library whose only version is a prerelease.',
        homepage: 'https://example.com/demo-prerelease/',
        docs_url: 'https://example.com/demo-prerelease/',
        repo_url: 'https://example.com/demo-prerelease-repo',
        resolved_from: 'registry',
        resolved_at: AT,
        versions: 1,
      },
      {
        id: 6,
        ecosystem: 'custom',
        name: 'demo-local',
        description: null,
        homepage: null,
        docs_url: null,
        repo_url: null,
        resolved_from: null,
        resolved_at: null,
        versions: 1,
      },
    ],
    versions: {
      'pypi/httpx': [
        { id: 11, version: '0.28.1', registry_confirmed: true, prerelease: false, created_at: AT, ecosystem: 'pypi', pages: 3 },
        { id: 12, version: '0.28.0b1', registry_confirmed: true, prerelease: true, created_at: AT, ecosystem: 'pypi', pages: 1 },
      ],
      'pypi/fastapi': [
        { id: 21, version: '0.115.0', registry_confirmed: true, prerelease: false, created_at: AT, ecosystem: 'pypi', pages: 2 },
        { id: 22, version: '0.114.0', registry_confirmed: false, prerelease: false, created_at: AT, ecosystem: 'pypi', pages: 0 },
      ],
      'pypi/semver': [
        { id: 31, version: '3.0.2', registry_confirmed: true, prerelease: false, created_at: AT, ecosystem: 'pypi', pages: 1 },
      ],
      'npm/semver': [
        { id: 41, version: '7.6.0', registry_confirmed: true, prerelease: false, created_at: AT, ecosystem: 'npm', pages: 1 },
      ],
      'pypi/demo-prerelease': [
        { id: 51, version: '0.2.0b1', registry_confirmed: true, prerelease: true, created_at: AT, ecosystem: 'pypi', pages: 1 },
      ],
      'custom/demo-local': [
        { id: 61, version: 'dev', registry_confirmed: false, prerelease: false, created_at: AT, ecosystem: 'custom', pages: 1 },
      ],
    },
    pages: {
      'pypi/httpx@0.28.1': [
        { id: 101, url: 'https://www.python-httpx.org/quickstart/', title: 'Quickstart', chunks: 4 },
        { id: 102, url: 'https://www.python-httpx.org/api/', title: 'API Reference', chunks: 8 },
        { id: 103, url: 'https://www.python-httpx.org/advanced/', title: 'Advanced Usage', chunks: 2 },
      ],
      'pypi/httpx@0.28.0b1': [
        { id: 104, url: 'https://www.python-httpx.org/quickstart/', title: 'Quickstart', chunks: 4 },
      ],
      'pypi/fastapi@0.115.0': [
        { id: 201, url: 'https://fastapi.tiangolo.com/tutorial/', title: 'Tutorial', chunks: 6 },
        { id: 202, url: 'https://fastapi.tiangolo.com/reference/', title: 'Reference', chunks: 5 },
      ],
      'pypi/fastapi@0.114.0': [],
      'pypi/semver@3.0.2': [
        { id: 301, url: 'https://pypi.org/project/semver/', title: 'semver · PyPI', chunks: 2 },
      ],
      'npm/semver@7.6.0': [
        { id: 401, url: 'https://github.com/npm/node-semver', title: 'semver', chunks: 3 },
      ],
      'pypi/demo-prerelease@0.2.0b1': [
        { id: 501, url: 'https://example.com/demo-prerelease/', title: 'Demo Prerelease', chunks: 2 },
      ],
      'custom/demo-local@dev': [
        { id: 601, url: 'https://example.com/demo-local/', title: 'Demo Local', chunks: 2 },
      ],
    },
    pageGroups: {
      'pypi/httpx@0.28.1': 'sg-httpx',
      'pypi/httpx@0.28.0b1': 'sg-httpx-prerelease',
      'pypi/fastapi@0.115.0': 'sg-fastapi',
      'pypi/fastapi@0.114.0': 'sg-fastapi-old',
      'pypi/semver@3.0.2': 'sg-semver-pypi',
      'npm/semver@7.6.0': 'sg-semver-npm',
      'pypi/demo-prerelease@0.2.0b1': 'sg-demo-prerelease',
      'custom/demo-local@dev': 'sg-demo-local',
    },
    searchItems: [
      {
        id: 1011,
        url: 'https://www.python-httpx.org/quickstart/',
        score: 0.92,
        snippet: 'Use httpx.get to fetch a URL with connection pooling.',
        title: 'Quickstart',
        path: null,
        library: 'httpx',
        version: '0.28.1',
        source_group_id: 'sg-httpx',
        chunk_id: 'c-1011',
        page_id: 101,
        sort_order: 1,
        _ecosystem: 'pypi',
        _blockType: 'narrative',
        _deprecated: false,
        _aligned: true,
      },
      {
        id: 1021,
        url: 'https://www.python-httpx.org/api/',
        score: 0.81,
        snippet: 'The Client class keeps configuration across requests.',
        title: 'API Reference',
        path: '/api/',
        library: 'httpx',
        version: '0.28.1',
        source_group_id: 'sg-httpx',
        chunk_id: 'c-1021',
        page_id: 102,
        sort_order: 1,
        _ecosystem: 'pypi',
        _blockType: 'params',
        _deprecated: false,
        _aligned: true,
      },
      {
        id: 2011,
        url: 'https://fastapi.tiangolo.com/tutorial/',
        score: 0.88,
        snippet: 'Build an application with the FastAPI class and route decorators.',
        title: 'Tutorial',
        path: '/tutorial/',
        library: 'fastapi',
        version: '0.115.0',
        source_group_id: 'sg-fastapi',
        chunk_id: 'c-2011',
        page_id: 201,
        sort_order: 1,
        _ecosystem: 'pypi',
        _blockType: 'example',
        _deprecated: false,
        _aligned: true,
      },
      {
        id: 4011,
        url: 'https://github.com/npm/node-semver',
        score: 0.8,
        snippet: 'Parse and compare semantic versions in npm projects.',
        title: 'semver',
        path: null,
        library: 'semver',
        version: '7.6.0',
        source_group_id: 'sg-semver-npm',
        chunk_id: 'c-4011',
        page_id: 401,
        sort_order: 1,
        _ecosystem: 'npm',
        _blockType: 'narrative',
        _deprecated: true,
        _aligned: false,
      },
    ],
    apiRanks: [
      { api: 'httpx.get', calls: 42, scopes: 9, ...HTTPX },
      { api: 'httpx.Client.request', calls: 31, scopes: 7, ...HTTPX },
      { api: 'httpx.post', calls: 12, scopes: 4, ...HTTPX },
      { api: 'fastapi.FastAPI', calls: 11, scopes: 3, ...FASTAPI },
    ],
    apiArgs: [
      { args: { timeout: 5.0 }, count: 18, facet: null, facet_calls: null, facet_scopes: null, _api: 'httpx.get', ...HTTPX },
      { args: { follow_redirects: true }, count: 6, facet: null, facet_calls: null, facet_scopes: null, _api: 'httpx.get', ...HTTPX },
      { args: { title: 'demo' }, count: 3, facet: null, facet_calls: null, facet_scopes: null, _api: 'fastapi.FastAPI', ...FASTAPI },
    ],
    callRows: [
      {
        callee: 'httpx.get',
        caller: 'examples.fetch',
        caller_file: 'examples/fetch.py',
        line_start: 12,
        line_end: 14,
        confidence: 'EXTRACTED',
        resolve_kind: 'import',
        receiver: null,
        func: 'get',
        args: { url: 'https://example.com' },
        argument_count: 1,
        callee_entity_id: 2,
        caller_entity_id: null,
        _relationKind: 'direct',
        ...HTTPX,
      },
      {
        callee: 'httpx.post',
        caller: 'examples.submit',
        caller_file: 'examples/submit.py',
        line_start: 3,
        line_end: 5,
        confidence: 'INFERRED',
        resolve_kind: 'import',
        receiver: null,
        func: 'post',
        args: {},
        argument_count: 1,
        callee_entity_id: 4,
        caller_entity_id: null,
        _relationKind: 'direct',
        ...HTTPX,
      },
      {
        callee: 'httpx.Client.request',
        caller: null,
        caller_file: 'examples/forward.py',
        line_start: 30,
        line_end: 33,
        confidence: 'AMBIGUOUS',
        resolve_kind: 'attribute',
        receiver: 'client',
        func: 'request',
        args: { method: 'GET' },
        argument_count: 2,
        callee_entity_id: 3,
        caller_entity_id: null,
        _relationKind: 'direct',
        ...HTTPX,
      },
      {
        callee: 'fastapi.FastAPI',
        caller: 'examples.main',
        caller_file: 'examples/main.py',
        line_start: 5,
        line_end: 7,
        confidence: 'EXTRACTED',
        resolve_kind: 'import',
        receiver: null,
        func: 'FastAPI',
        args: { title: 'demo' },
        argument_count: 1,
        callee_entity_id: 5,
        caller_entity_id: null,
        _relationKind: 'direct',
        ...FASTAPI,
      },
    ],
    symbolRows: [
      {
        qualified_name: 'httpx.Client',
        kind: 'class',
        signature: 'Client(*, auth=None, params=None, headers=None)',
        params: ['auth', 'params', 'headers'],
        bases: ['object'],
        file: 'httpx/_client.py',
        line_start: 120,
        line_end: 210,
        param_types: [],
        return_type: '',
        has_doc: true,
        _entityId: 1,
        ...HTTPX,
      },
      {
        qualified_name: 'httpx.get',
        kind: 'function',
        signature: 'get(url, *, params=None)',
        params: ['url', 'params'],
        bases: [],
        file: 'httpx/_api.py',
        line_start: 10,
        line_end: 40,
        param_types: [],
        return_type: 'Response',
        has_doc: true,
        _entityId: 2,
        ...HTTPX,
      },
      {
        qualified_name: 'httpx.Client.request',
        kind: 'method',
        signature: 'request(method, url, *, params=None, timeout=None)',
        params: ['method', 'url', 'params', 'timeout'],
        bases: [],
        file: 'httpx/_client.py',
        line_start: 230,
        line_end: 280,
        param_types: [],
        return_type: 'Response',
        has_doc: true,
        _entityId: 3,
        ...HTTPX,
      },
      {
        qualified_name: 'httpx.post',
        kind: 'function',
        signature: 'post(url, *, data=None)',
        params: ['url', 'data'],
        bases: [],
        file: 'httpx/_api.py',
        line_start: 50,
        line_end: 70,
        param_types: [],
        return_type: 'Response',
        has_doc: false,
        _entityId: 4,
        ...HTTPX,
      },
      {
        qualified_name: 'fastapi.FastAPI',
        kind: 'class',
        signature: 'FastAPI(*, title=None)',
        params: ['title'],
        bases: ['object'],
        file: 'fastapi/applications.py',
        line_start: 100,
        line_end: 200,
        param_types: [],
        return_type: '',
        has_doc: true,
        _entityId: 5,
        ...FASTAPI,
      },
    ],
    importRows: [
      { importer_file: 'examples/fetch.py', alias: 'httpx', target: 'httpx', kind: 'module', ...HTTPX },
      { importer_file: 'examples/forward.py', alias: 'Client', target: 'httpx.Client', kind: 'name', ...HTTPX },
      { importer_file: 'examples/main.py', alias: 'FastAPI', target: 'fastapi.FastAPI', kind: 'name', ...FASTAPI },
    ],
    patternRows: [
      { pattern: ['httpx.get', 'response.raise_for_status'], support: 14, weighted_support: 12.5, ...HTTPX },
      { pattern: ['httpx.Client', 'httpx.Client.request'], support: 9, weighted_support: null, ...HTTPX },
      { pattern: ['fastapi.FastAPI', 'app.get'], support: 6, weighted_support: 5.0, ...FASTAPI },
    ],
    evidenceRows: [
      {
        library: 'httpx',
        version: '0.28.1',
        caller_file: 'examples/fetch.py',
        caller: 'examples.fetch',
        calls: [
          { callee: 'httpx.get', args: { url: 'https://example.com' }, line_start: 12, line_end: 14, confidence: 'EXTRACTED', resolve_kind: 'import' },
          { callee: 'response.raise_for_status', args: {}, line_start: 15, line_end: 15, confidence: 'EXTRACTED', resolve_kind: 'attribute' },
        ],
        matched: [0, 1],
        rendered: 'httpx.get(...) ; response.raise_for_status()',
        snippet: 'httpx.get(url)\nresponse.raise_for_status()',
        caller_signature: 'def fetch(url)',
        caller_params: ['url'],
        _pattern: ['httpx.get', 'response.raise_for_status'],
        ...HTTPX,
      },
    ],
    treeRows: [
      { path: 'httpx.get', kind: 'api', calls: 42, scopes: 9, ...HTTPX },
      { path: 'timeout', kind: 'feature', calls: 18, scopes: 5, ...HTTPX },
      { path: 'fastapi.FastAPI', kind: 'api', calls: 11, scopes: 3, ...FASTAPI },
    ],
    clusterRows: [
      { members: ['httpx.get', 'response.raise_for_status'], size: 2, representative: 'httpx.get', ...HTTPX },
      { members: ['fastapi.FastAPI', 'app.get'], size: 2, representative: 'fastapi.FastAPI', ...FASTAPI },
    ],
    labelRows: [
      {
        pattern: ['httpx.get', 'response.raise_for_status'],
        pattern_hash: 'ph-fetch-check',
        model: 'mock-model',
        prompt_version: '1',
        name: 'Fetch then check',
        summary: 'Fetch a URL and check the response status.',
        category_path: ['http', 'client'],
        workflow: 'fetch-check',
        related_apis: ['httpx.get', 'response.raise_for_status'],
        ...HTTPX,
      },
    ],
    clusterLabelRows: [
      {
        cluster_key: 'ck-httpx-direct',
        members: ['httpx.get', 'httpx.post'],
        model: 'mock-model',
        prompt_version: '1',
        name: 'Direct HTTP calls',
        summary: 'Module-level convenience functions.',
        category_path: ['http'],
        workflow: 'direct-call',
        related_apis: ['httpx.get', 'httpx.post'],
        source_note: 'mock seed',
        ...HTTPX,
      },
    ],
    driftRows: [
      { kind: 'pattern', pattern: ['httpx.get'], support_before: 20, support_after: 14, calls_before: 30, calls_after: 18, delta: -6, ...HTTPX },
      { kind: 'facet', facet: 'ecosystem', value: 'pypi', support_before: 40, support_after: 44, calls_before: 60, calls_after: 66, delta: 4, ...HTTPX },
    ],
    docInsight: {
      features: [
        { document_id: 1011, facet: 'block_type', kind: 'narrative', details: { summary: 'Quickstart guidance.' }, ...HTTPX },
        { document_id: 2011, facet: 'block_type', kind: 'example', details: { summary: 'Application setup example.' }, ...FASTAPI },
      ],
      links: [
        { document_id: 1011, api: 'httpx.get', match_kind: 'mention', confidence: 0.92, evidence: {}, feature_nodes: ['timeout'], ...HTTPX },
        { document_id: 1021, api: 'httpx.Client', match_kind: 'definition', confidence: 0.88, evidence: {}, feature_nodes: ['pooling'], ...HTTPX },
        { document_id: 2011, api: 'fastapi.FastAPI', match_kind: 'mention', confidence: 0.9, evidence: {}, feature_nodes: ['routing'], ...FASTAPI },
      ],
      coverage: [
        { document_id: 1011, pattern_hash: 'ph-fetch-check', pattern: ['httpx.get', 'response.raise_for_status'], covered_kind: 'example_code', support: 14, ...HTTPX },
        { document_id: 2011, pattern_hash: 'ph-fastapi-app', pattern: ['fastapi.FastAPI', 'app.get'], covered_kind: 'example_code', support: 6, ...FASTAPI },
      ],
      consistency: [
        { document_id: 1011, facet: 'timeout', verdict: 'match', note: 'Docs recommend an explicit timeout.', evidence_hash: 'eh-1', model: 'rule', prompt_version: '', updated_at: AT, ...HTTPX },
        { document_id: 1021, facet: 'client-reuse', verdict: 'drift', note: 'Shared-client reuse appears in prose only.', evidence_hash: 'eh-2', model: 'mock-model', prompt_version: '1', updated_at: AT, ...HTTPX },
      ],
    },
    graphNodes: [
      { id: 'n-client', label: 'httpx.Client', kind: 'symbol', source_table: 'api_entities', source_id: 1, version_id: 11, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', weight: 1, url: '', path: '', file: 'httpx/_client.py', line_start: 120, line_end: 210, ...HTTPX },
      { id: 'n-get', label: 'httpx.get', kind: 'symbol', source_table: 'api_entities', source_id: 2, version_id: 11, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', weight: 0.9, url: '', path: '', file: 'httpx/_api.py', line_start: 10, line_end: 40, ...HTTPX },
      { id: 'n-request', label: 'httpx.Client.request', kind: 'symbol', source_table: 'api_entities', source_id: 3, version_id: 11, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', weight: 0.8, url: '', path: '', file: 'httpx/_client.py', line_start: 230, line_end: 280, ...HTTPX },
      { id: 'n-post', label: 'httpx.post', kind: 'symbol', source_table: 'api_entities', source_id: 4, version_id: 11, tenant_id: 'default', confidence: 'AMBIGUOUS', evidence_ref: '', weight: 0.4, url: '', path: '', file: 'httpx/_api.py', line_start: 50, line_end: 70, ...HTTPX },
      { id: 'n-fastapi', label: 'fastapi.FastAPI', kind: 'symbol', source_table: 'api_entities', source_id: 5, version_id: 21, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', weight: 0.9, url: '', path: '', file: 'fastapi/applications.py', line_start: 100, line_end: 200, ...FASTAPI },
      { id: 'd-quickstart', label: 'Quickstart', kind: 'document', source_table: 'pages', source_id: 101, version_id: 11, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', url: 'https://www.python-httpx.org/quickstart/', path: '', file: '', weight: 0.7, ...HTTPX },
      { id: 'd-api', label: 'API Reference', kind: 'document', source_table: 'pages', source_id: 102, version_id: 11, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', url: 'https://www.python-httpx.org/api/', path: '', file: '', weight: 0.6, ...HTTPX },
      { id: 'd-tutorial', label: 'Tutorial', kind: 'document', source_table: 'pages', source_id: 201, version_id: 21, tenant_id: 'default', confidence: 'EXTRACTED', evidence_ref: '', url: 'https://fastapi.tiangolo.com/tutorial/', path: '', file: '', weight: 0.7, ...FASTAPI },
    ],
    graphEdges: [
      { id: 'e-1', source: 'n-get', target: 'd-quickstart', relation: 'documented_by', confidence: 'EXTRACTED', source_table: 'doc_api_links', version_id: 11, tenant_id: 'default', evidence_ref: '', weight: 0.8, ...HTTPX },
      { id: 'e-2', source: 'n-client', target: 'n-request', relation: 'contains', confidence: 'EXTRACTED', source_table: 'api_entities', version_id: 11, tenant_id: 'default', evidence_ref: '', weight: 0.9, ...HTTPX },
      { id: 'e-3', source: 'n-request', target: 'd-api', relation: 'documented_by', confidence: 'INFERRED', source_table: 'doc_api_links', version_id: 11, tenant_id: 'default', evidence_ref: '', weight: 0.5, ...HTTPX },
      { id: 'e-4', source: 'n-get', target: 'n-post', relation: 'related', confidence: 'AMBIGUOUS', source_table: 'links', version_id: 11, tenant_id: 'default', evidence_ref: '', weight: 0.3, ...HTTPX },
      { id: 'e-5', source: 'n-post', target: 'd-api', relation: 'documented_by', confidence: 'EXTRACTED', source_table: 'doc_api_links', version_id: 11, tenant_id: 'default', evidence_ref: '', weight: 0.6, ...HTTPX },
      { id: 'e-6', source: 'n-fastapi', target: 'd-tutorial', relation: 'documented_by', confidence: 'EXTRACTED', source_table: 'doc_api_links', version_id: 21, tenant_id: 'default', evidence_ref: '', weight: 0.8, ...FASTAPI },
    ],
    candidates: [
      {
        ecosystem: 'pypi',
        name: 'httpx',
        version: '0.28.1',
        description: 'A next generation HTTP client.',
        docs_url: 'https://www.python-httpx.org/',
        candidates: ['httpx'],
        homepage: 'https://www.python-httpx.org/',
        repo_url: 'https://github.com/encode/httpx',
        popularity: 0.98,
        updated: '2026-05-01',
        exact: true,
        rank: 1,
        source: 'registry',
      },
      {
        ecosystem: 'pypi',
        name: 'fastapi',
        version: '0.115.0',
        description: 'Modern web framework for building APIs.',
        docs_url: 'https://fastapi.tiangolo.com/',
        candidates: ['fastapi'],
        homepage: 'https://fastapi.tiangolo.com/',
        repo_url: 'https://github.com/fastapi/fastapi',
        popularity: 0.97,
        updated: '2026-05-20',
        exact: true,
        rank: 2,
        source: 'registry',
      },
      {
        ecosystem: 'npm',
        name: 'semver',
        version: '7.6.0',
        description: 'The semver parser for npm.',
        docs_url: 'https://github.com/npm/node-semver#readme',
        candidates: ['semver'],
        homepage: 'https://www.npmjs.com/package/semver',
        repo_url: 'https://github.com/npm/node-semver',
        popularity: 0.9,
        updated: '2026-04-11',
        exact: true,
        rank: 3,
        source: 'registry',
      },
      {
        ecosystem: 'pypi',
        name: 'demo-prerelease',
        version: '0.2.0b1',
        description: 'Preview-only library whose only version is a prerelease.',
        docs_url: 'https://example.com/demo-prerelease/',
        candidates: ['demo-prerelease'],
        homepage: 'https://example.com/demo-prerelease/',
        repo_url: 'https://example.com/demo-prerelease-repo',
        popularity: 0.1,
        updated: '2026-01-01',
        exact: false,
        rank: 4,
        source: 'registry',
      },
    ],
    dependencies: {
      'pypi/httpx@0.28.1': [
        { ecosystem: 'pypi', name: 'certifi', req: '>=2017.4.17', source_file: 'pyproject.toml' },
        { ecosystem: 'pypi', name: 'httpcore', req: '==1.*', source_file: 'pyproject.toml' },
      ],
      'pypi/httpx@0.28.0b1': [
        { ecosystem: 'pypi', name: 'httpcore', req: '==1.*', source_file: 'pyproject.toml' },
      ],
      'pypi/fastapi@0.115.0': [
        { ecosystem: 'pypi', name: 'starlette', req: '>=0.37,<1.0', source_file: 'pyproject.toml' },
        { ecosystem: 'pypi', name: 'pydantic', req: '>=1.7.4,<3.0.0', source_file: 'pyproject.toml' },
      ],
      'pypi/fastapi@0.114.0': [],
      'pypi/semver@3.0.2': [],
      'npm/semver@7.6.0': [],
      'pypi/demo-prerelease@0.2.0b1': [],
      'custom/demo-local@dev': [],
    },
    review: [
      {
        entity_id: 501,
        status: 'pending',
        updated_at: AT,
        callee: 'httpx.get',
        caller_file: 'examples/fetch.py',
        caller: 'examples.fetch',
        confidence: 'EXTRACTED',
        args: { url: 'https://example.com' },
        line_start: 12,
        line_end: 14,
      },
      {
        entity_id: 502,
        status: 'approved',
        updated_at: AT,
        callee: 'httpx.post',
        caller_file: 'examples/submit.py',
        caller: 'examples.submit',
        confidence: 'INFERRED',
        args: {},
        line_start: 3,
        line_end: 5,
      },
      {
        entity_id: 503,
        status: 'conflict',
        updated_at: AT,
        callee: 'httpx.Client.request',
        caller_file: 'examples/forward.py',
        caller: null,
        confidence: 'AMBIGUOUS',
        args: {},
        line_start: 30,
        line_end: 33,
      },
    ],
    feedback: [
      {
        id: 1,
        tenant_id: 'default',
        principal_id: 12,
        entity_type: 'call_instance',
        entity_id: 501,
        kind: 'correction',
        body: 'Receiver should be a Client instance.',
        status: 'open',
        created_at: AT,
        resolved_by: null,
        resolved_at: null,
      },
      {
        id: 2,
        tenant_id: 'default',
        principal_id: 12,
        entity_type: 'call_instance',
        entity_id: 503,
        kind: 'question',
        body: 'Is this dynamic dispatch?',
        status: 'resolved',
        created_at: AT,
        resolved_by: 13,
        resolved_at: AT,
      },
      {
        id: 3,
        tenant_id: 'default',
        principal_id: 11,
        entity_type: 'call_instance',
        entity_id: 502,
        kind: 'general',
        body: 'Confirmed: module-level post call is correct.',
        status: 'acknowledged',
        created_at: AT,
        resolved_by: null,
        resolved_at: null,
      },
    ],
    jobs: [
      { id: 1, kind: 'mine_patterns', status: 'done', error: null, finished_at: AT, params: { library: 'httpx', version: '0.28.1' }, result: { patterns: 2, total_support: 23 }, polls: 0 },
      { id: 2, kind: 'mine_patterns', status: 'running', error: null, finished_at: null, params: { library: 'fastapi', version: '0.115.0' }, polls: 0 },
      { id: 3, kind: 'induce_labels', status: 'failed', error: 'upstream timeout', finished_at: AT, params: { library: 'httpx', version: '0.28.1', topn: 10 }, polls: 0 },
      { id: 4, kind: 'mine_patterns', status: 'pending', error: null, finished_at: null, params: { library: 'httpx', version: '0.28.1' }, polls: 0 },
      { id: 5, kind: 'scrape_docs', status: 'done', error: null, finished_at: AT, params: { library: 'fastapi', version: '0.115.0', start_url: 'https://fastapi.tiangolo.com/', ecosystem: 'pypi', index_request_id: 3 }, result: { pages: 2, chunks: 11 }, polls: 0 },
      { id: 6, kind: 'index_repo', status: 'running', error: null, finished_at: null, params: { library: 'httpx', version: '0.28.1', source: 'encode/httpx@main', index_request_id: 2 }, polls: 0 },
      { id: 7, kind: 'index_repo', status: 'failed', error: 'clone failed: repository not found', finished_at: AT, params: { library: 'semver', version: '', source: 'npm/semver@main', ecosystem: 'npm', index_request_id: 4 }, polls: 0 },
    ],
    indexRequests: [
      {
        id: 1,
        tenant_id: 'default',
        principal_id: 12,
        requester: 'demo-developer',
        kind: 'docs',
        target: 'docs|pypi|httpx|0.28.1|https://www.python-httpx.org/',
        source: 'https://www.python-httpx.org/',
        params: { kind: 'docs', library: 'httpx', version: '0.28.1', ecosystem: 'pypi', start_url: 'https://www.python-httpx.org/', prefilter: false, scope: {}, update: false, fresh: false, include_prerelease: false, resolved_from: 'registry', registry_confirmed: true },
        status: 'pending',
        dedupe_key: dedupeKey('seed-request-1'),
        approved_by: null,
        reject_reason: '',
        job_id: null,
        error: '',
        created_at: AT,
        updated_at: AT,
      },
      {
        id: 2,
        tenant_id: 'default',
        principal_id: 12,
        requester: 'demo-developer',
        kind: 'repo',
        target: 'repo|pypi|httpx|0.28.1|encode/httpx@main',
        source: 'encode/httpx@main',
        params: { kind: 'repo', library: 'httpx', version: '0.28.1', ecosystem: 'pypi', source: 'encode/httpx@main', prefilter: false, update: false, fresh: false, include_prerelease: false, resolved_from: 'registry', registry_confirmed: true },
        status: 'approved',
        dedupe_key: dedupeKey('seed-request-2'),
        approved_by: 13,
        reject_reason: '',
        job_id: 6,
        error: '',
        created_at: AT,
        updated_at: AT,
      },
      {
        id: 3,
        tenant_id: 'default',
        principal_id: 14,
        requester: 'demo-sys-admin',
        kind: 'docs',
        target: 'docs|pypi|fastapi|0.115.0|https://fastapi.tiangolo.com/',
        source: 'https://fastapi.tiangolo.com/',
        params: { kind: 'docs', library: 'fastapi', version: '0.115.0', ecosystem: 'pypi', start_url: 'https://fastapi.tiangolo.com/', prefilter: false, scope: {}, update: false, fresh: false, include_prerelease: false, resolved_from: 'registry', registry_confirmed: true },
        status: 'done',
        dedupe_key: dedupeKey('seed-request-3'),
        approved_by: 13,
        reject_reason: '',
        job_id: 5,
        error: '',
        created_at: AT,
        updated_at: AT,
      },
      {
        id: 4,
        tenant_id: 'default',
        principal_id: 12,
        requester: 'demo-developer',
        kind: 'repo',
        target: 'repo|npm|semver||npm/semver@main',
        source: 'npm/semver@main',
        params: { kind: 'repo', library: 'semver', version: '', ecosystem: 'npm', source: 'npm/semver@main', prefilter: false, update: false, fresh: false, include_prerelease: false, resolved_from: 'registry', registry_confirmed: true },
        status: 'failed',
        dedupe_key: dedupeKey('seed-request-4'),
        approved_by: 13,
        reject_reason: '',
        job_id: 7,
        error: 'clone failed: repository not found',
        created_at: AT,
        updated_at: AT,
      },
      {
        id: 5,
        tenant_id: 'default',
        principal_id: 11,
        requester: 'demo-external',
        kind: 'docs',
        target: 'docs|pypi|semver|3.0.2|https://pypi.org/project/semver/',
        source: 'https://pypi.org/project/semver/',
        params: { kind: 'docs', library: 'semver', version: '3.0.2', ecosystem: 'pypi', start_url: 'https://pypi.org/project/semver/', prefilter: false, scope: {}, update: false, fresh: false, include_prerelease: false, resolved_from: 'registry', registry_confirmed: true },
        status: 'rejected',
        dedupe_key: dedupeKey('seed-request-5'),
        approved_by: null,
        reject_reason: 'out of scope',
        job_id: null,
        error: '',
        created_at: AT,
        updated_at: AT,
      },
      {
        id: 6,
        tenant_id: 'default',
        principal_id: 12,
        requester: 'demo-developer',
        kind: 'repo',
        target: 'repo|custom|demo-local|dev|local:demo-local',
        source: 'local:demo-local',
        params: { kind: 'repo', library: 'demo-local', version: 'dev', ecosystem: 'custom', source: 'local:demo-local', prefilter: false, update: false, fresh: false, include_prerelease: false, resolved_from: 'explicit', registry_confirmed: false },
        status: 'cancelled',
        dedupe_key: dedupeKey('seed-request-6'),
        approved_by: null,
        reject_reason: '',
        job_id: null,
        error: '',
        created_at: AT,
        updated_at: AT,
      },
    ],
    principals: [
      {
        id: 1,
        tenant_id: 'default',
        kind: 'human',
        name: 'dev-operator',
        status: 'active',
        roles: ['developer'],
        scopes: scanners.developer,
        conflicting: [],
      },
      {
        id: 2,
        tenant_id: 'default',
        kind: 'service',
        name: 'ci-bot',
        status: 'active',
        roles: ['reader'],
        scopes: ['read'],
        conflicting: [],
      },
      {
        id: 3,
        tenant_id: 'default',
        kind: 'human',
        name: 'conflict-operator',
        status: 'active',
        roles: ['developer', 'kb_admin'],
        scopes: [...new Set([...scanners.developer, ...scanners.kbAdmin])],
        conflicting: [['developer', 'kb_admin']],
      },
      {
        id: 4,
        tenant_id: 'default',
        kind: 'service',
        name: 'dormant-bot',
        status: 'suspended',
        roles: ['reader'],
        scopes: ['read'],
        conflicting: [],
      },
      {
        id: 11,
        tenant_id: 'default',
        kind: 'human',
        name: 'demo-external',
        status: 'active',
        roles: ['external'],
        scopes: scanners.external,
        conflicting: [],
      },
      {
        id: 12,
        tenant_id: 'default',
        kind: 'human',
        name: 'demo-developer',
        status: 'active',
        roles: ['developer'],
        scopes: scanners.developer,
        conflicting: [],
      },
      {
        id: 13,
        tenant_id: 'default',
        kind: 'human',
        name: 'demo-kb-admin',
        status: 'active',
        roles: ['kb_admin'],
        scopes: scanners.kbAdmin,
        conflicting: [],
      },
      {
        id: 14,
        tenant_id: 'default',
        kind: 'human',
        name: 'demo-sys-admin',
        status: 'active',
        roles: ['sys_admin'],
        scopes: scanners.sysAdmin,
        conflicting: [],
      },
      {
        id: 15,
        tenant_id: 'default',
        kind: 'human',
        name: 'demo-platform-admin',
        status: 'active',
        roles: ['platform_admin'],
        scopes: scanners.platformAdmin,
        conflicting: [],
      },
    ],
    devPrincipal: {
      // Debug convenience, not a role specimen: dev mode skips authentication,
      // so this identity deliberately carries every scope. Role behavior must
      // be tested with the enforced preview demo names instead.
      id: 1,
      name: 'dev-operator',
      kind: 'human',
      tenant_id: 'default',
      roles: ['platform_admin'],
      scopes: [...scanners.platformAdmin, 'feedback:read:own'],
    },
    enforcedPrincipal: {
      id: 1,
      name: 'api-operator',
      kind: 'human',
      tenant_id: 'default',
      roles: ['platform_admin'],
      scopes: scanners.platformAdmin,
    },
    previewIdentities: [
      // Demo login names for enforced preview mode: the key a visitor pastes
      // on the login page selects one of these single-role identities, so the
      // real login-guard-sidebar path can be exercised per role. Scope sets
      // mirror ROLE_OPTIONS in utils/roles.ts one by one.
      {
        id: 11,
        name: 'demo-external',
        kind: 'human',
        tenant_id: 'default',
        roles: ['external'],
        scopes: scanners.external,
      },
      {
        id: 12,
        name: 'demo-developer',
        kind: 'human',
        tenant_id: 'default',
        roles: ['developer'],
        scopes: scanners.developer,
      },
      {
        id: 13,
        name: 'demo-kb-admin',
        kind: 'human',
        tenant_id: 'default',
        roles: ['kb_admin'],
        scopes: scanners.kbAdmin,
      },
      {
        id: 14,
        name: 'demo-sys-admin',
        kind: 'human',
        tenant_id: 'default',
        roles: ['sys_admin'],
        scopes: scanners.sysAdmin,
      },
      {
        id: 15,
        name: 'demo-platform-admin',
        kind: 'human',
        tenant_id: 'default',
        roles: ['platform_admin'],
        scopes: scanners.platformAdmin,
      },
    ],
    keys: [
      {
        id: 1,
        principal_id: 1,
        key_prefix: 'libref_mock1',
        scopes: ['read'],
        expires_at: null,
        revoked_at: null,
        last_used_at: null,
        created_at: AT,
      },
      {
        id: 2,
        principal_id: 13,
        key_prefix: 'libref_mock2',
        scopes: ['read', 'index:approve'],
        expires_at: null,
        revoked_at: null,
        last_used_at: AT,
        created_at: AT,
      },
      {
        id: 3,
        principal_id: 2,
        key_prefix: 'libref_mock3',
        scopes: ['read'],
        expires_at: null,
        revoked_at: AT,
        last_used_at: null,
        created_at: AT,
      },
      {
        id: 4,
        principal_id: 1,
        key_prefix: 'libref_mock4',
        scopes: ['read'],
        expires_at: '2026-01-01T00:00:00Z',
        revoked_at: null,
        last_used_at: '2026-01-15T00:00:00Z',
        created_at: AT,
      },
    ],
    quotas: [
      { tenant_id: 'default', principal_id: null, resource: 'http_requests', limit_value: 1000, window_type: 'hour', updated_at: AT },
      { tenant_id: 'default', principal_id: null, resource: 'job_submissions', limit_value: 20, window_type: 'day', updated_at: AT },
      { tenant_id: 'default', principal_id: 12, resource: 'llm_prompt_tokens', limit_value: 5000, window_type: 'hour', updated_at: AT },
      { tenant_id: 'default', principal_id: null, resource: 'snapshot_bytes', limit_value: 0, window_type: 'month', updated_at: AT },
    ],
    sources: [],
    nextIds: { job: 8, request: 7, feedback: 4, key: 5, source: 100, principal: 16, library: 10, version: 100 },
  };
}
