// Seed data for the in-memory mock store.
// The store copies these values at startup, so every mutation performed through
// the mock API is discarded on reload. Shapes follow the OpenAPI schema; only
// one representative row per view plus one empty-adjacent case is seeded.
import type { components } from '../api/schema';

type LibraryRow = components['schemas']['LibraryRow'];
type VersionRow = components['schemas']['VersionRow'];
type PageRow = components['schemas']['PageRow'];
type SearchItem = components['schemas']['SearchItem'];
type AnswerCitation = components['schemas']['AnswerCitation'];
type ApiRankRow = components['schemas']['ApiRankRow'];
type ApiArgRow = components['schemas']['ApiArgRow'];
type CallRow = components['schemas']['CallRow'];
type SymbolRow = components['schemas']['SymbolRow'];
type ImportEdgeRow = components['schemas']['ImportEdgeRow'];
type PatternRow = components['schemas']['PatternRow'];
type EvidenceRow = components['schemas']['EvidenceRow'];
type FacetRow = components['schemas']['FacetRow'];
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

export interface MutableJob {
  id: number;
  kind: 'mine_patterns' | 'induce_labels' | 'scrape_docs' | 'index_repo';
  status: 'pending' | 'running' | 'done' | 'failed';
  error: string | null;
  finished_at: string | null;
  params: Record<string, unknown>;
}

export interface Seed {
  fingerprint: string;
  libraries: LibraryRow[];
  versions: Record<string, VersionRow[]>;
  pages: Record<string, PageRow[]>;
  searchItems: SearchItem[];
  answerCitations: AnswerCitation[];
  apiRanks: ApiRankRow[];
  apiArgs: ApiArgRow[];
  callRows: CallRow[];
  symbolRows: SymbolRow[];
  importRows: ImportEdgeRow[];
  patternRows: PatternRow[];
  evidenceRows: EvidenceRow[];
  facetRows: FacetRow[];
  graphNodes: GraphNode[];
  graphEdges: GraphEdge[];
  candidates: DiscoveryCandidate[];
  dependencies: DependencyRow[];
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
  nextIds: {
    job: number;
    request: number;
    feedback: number;
    key: number;
    source: number;
  };
}

const AT = '2026-06-01T00:00:00Z';

export function createSeed(): Seed {
  return {
    fingerprint: 'mock-fingerprint-1',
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
    ],
    versions: {
      'pypi/httpx': [
        {
          id: 11,
          version: '0.28.1',
          registry_confirmed: true,
          prerelease: false,
          created_at: AT,
          ecosystem: 'pypi',
          pages: 3,
        },
        {
          id: 12,
          version: '0.28.0b1',
          registry_confirmed: true,
          prerelease: true,
          created_at: AT,
          ecosystem: 'pypi',
          pages: 1,
        },
      ],
      'pypi/fastapi': [
        {
          id: 21,
          version: '0.115.0',
          registry_confirmed: true,
          prerelease: false,
          created_at: AT,
          ecosystem: 'pypi',
          pages: 2,
        },
      ],
    },
    pages: {
      'httpx@0.28.1': [
        { id: 101, url: 'https://www.python-httpx.org/quickstart/', title: 'Quickstart', chunks: 4 },
        { id: 102, url: 'https://www.python-httpx.org/api/', title: 'API Reference', chunks: 8 },
        { id: 103, url: 'https://www.python-httpx.org/advanced/', title: 'Advanced Usage', chunks: 2 },
      ],
      'httpx@0.28.0b1': [
        { id: 104, url: 'https://www.python-httpx.org/quickstart/', title: 'Quickstart', chunks: 4 },
      ],
      'fastapi@0.115.0': [
        { id: 201, url: 'https://fastapi.tiangolo.com/tutorial/', title: 'Tutorial', chunks: 6 },
        { id: 202, url: 'https://fastapi.tiangolo.com/reference/', title: 'Reference', chunks: 5 },
      ],
    },
    searchItems: [
      {
        id: 1001,
        url: 'https://www.python-httpx.org/quickstart/',
        score: 0.92,
        snippet: 'Use httpx.get to fetch a URL with connection pooling.',
        title: 'Quickstart',
        path: null,
        library: 'httpx',
        version: '0.28.1',
        source_group_id: 'sg-httpx',
        chunk_id: 'c-1001',
        page_id: 101,
        sort_order: 1,
      },
      {
        id: 1002,
        url: 'https://www.python-httpx.org/api/',
        score: 0.81,
        snippet: 'The Client class keeps configuration across requests.',
        title: 'API Reference',
        path: null,
        library: 'httpx',
        version: '0.28.1',
        source_group_id: 'sg-httpx',
        chunk_id: 'c-1002',
        page_id: 102,
        sort_order: 2,
      },
    ],
    answerCitations: [
      {
        url: 'https://www.python-httpx.org/quickstart/',
        title: 'Quickstart',
        id: 1001,
        library: 'httpx',
        version: '0.28.1',
        source_group_id: 'sg-httpx',
        chunk_id: 'c-1001',
        page_id: 101,
        sort_order: 1,
      },
    ],
    apiRanks: [
      { api: 'httpx.get', calls: 42, scopes: 9 },
      { api: 'httpx.Client.request', calls: 31, scopes: 7 },
      { api: 'httpx.post', calls: 12, scopes: 4 },
    ],
    apiArgs: [
      { args: { timeout: 5.0 }, count: 18, facet: null, facet_calls: null, facet_scopes: null },
      { args: { follow_redirects: true }, count: 6, facet: null, facet_calls: null, facet_scopes: null },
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
        callee_entity_id: 501,
        caller_entity_id: 502,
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
        callee_entity_id: 503,
        caller_entity_id: null,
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
      },
    ],
    importRows: [
      { importer_file: 'examples/fetch.py', alias: 'httpx', target: 'httpx', kind: 'module' },
      { importer_file: 'examples/forward.py', alias: 'Client', target: 'httpx.Client', kind: 'name' },
    ],
    patternRows: [
      { pattern: ['httpx.get', 'response.raise_for_status'], support: 14, weighted_support: 12.5 },
      { pattern: ['httpx.Client', 'client.request'], support: 9, weighted_support: null },
    ],
    evidenceRows: [
      {
        library: 'httpx',
        version: '0.28.1',
        caller_file: 'examples/fetch.py',
        caller: 'examples.fetch',
        calls: [{ callee: 'httpx.get', args: {}, line_start: 12, line_end: 12, confidence: 'EXTRACTED', resolve_kind: 'import' }],
        matched: [0, 1],
        rendered: 'httpx.get(...) ; response.raise_for_status()',
        snippet: null,
        caller_signature: 'def fetch(url)',
        caller_params: ['url'],
      },
    ],
    facetRows: [
      { facet: 'ecosystem', value: 'pypi', calls: 73, scopes: 16 },
      { facet: 'confidence', value: 'EXTRACTED', calls: 61, scopes: 12 },
    ],
    graphNodes: [
      { id: 'n-client', label: 'httpx.Client', kind: 'symbol', source_table: 'symbols', source_id: 1, confidence: 'EXTRACTED', evidence_ref: '', weight: 1, url: '', path: '', file: '' },
      { id: 'n-get', label: 'httpx.get', kind: 'symbol', source_table: 'symbols', source_id: 2, confidence: 'EXTRACTED', evidence_ref: '', weight: 0.9, url: '', path: '', file: '' },
      { id: 'd-quickstart', label: 'Quickstart', kind: 'document', source_table: 'pages', source_id: 101, confidence: 'EXTRACTED', evidence_ref: '', url: 'https://www.python-httpx.org/quickstart/', path: '', file: '', weight: 0.7 },
    ],
    graphEdges: [
      { id: 'e-1', source: 'n-get', target: 'd-quickstart', relation: 'documented_by', confidence: 'EXTRACTED', source_table: 'links', evidence_ref: '', weight: 0.8 },
      { id: 'e-2', source: 'n-client', target: 'n-get', relation: 'related', confidence: 'INFERRED', source_table: 'links', evidence_ref: '', weight: 0.5 },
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
    ],
    dependencies: [
      { ecosystem: 'pypi', name: 'certifi', req: '>=2017.4.17', source_file: 'pyproject.toml' },
      { ecosystem: 'pypi', name: 'httpcore', req: '==1.*', source_file: 'pyproject.toml' },
    ],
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
        principal_id: 1,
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
        principal_id: 1,
        entity_type: 'call_instance',
        entity_id: 503,
        kind: 'question',
        body: 'Is this dynamic dispatch?',
        status: 'resolved',
        created_at: AT,
        resolved_by: 1,
        resolved_at: AT,
      },
    ],
    jobs: [
      { id: 1, kind: 'mine_patterns', status: 'done', error: null, finished_at: AT, params: { library: 'httpx', version: '0.28.1' } },
      { id: 2, kind: 'mine_patterns', status: 'running', error: null, finished_at: null, params: { library: 'fastapi', version: '0.115.0' } },
      { id: 3, kind: 'induce_labels', status: 'failed', error: 'upstream timeout', finished_at: AT, params: { library: 'httpx', version: '0.28.1' } },
      { id: 4, kind: 'mine_patterns', status: 'pending', error: null, finished_at: null, params: { library: 'httpx', version: '0.28.1' } },
    ],
    indexRequests: [
      {
        id: 1,
        tenant_id: 'default',
        principal_id: 1,
        requester: 'dev-operator',
        kind: 'docs',
        target: 'httpx@0.28.1',
        source: 'doc_snippet',
        params: { library: 'httpx', version: '0.28.1', prefilter: false, update: false, fresh: false, include_prerelease: false },
        status: 'pending',
        dedupe_key: 'docs:httpx@0.28.1',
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
        principal_id: 1,
        requester: 'dev-operator',
        kind: 'repo',
        target: 'encode/httpx@main',
        source: 'reference_project',
        params: { library: 'httpx', version: '0.28.1', prefilter: false, update: false, fresh: false, include_prerelease: false },
        status: 'approved',
        dedupe_key: 'repo:encode/httpx@main',
        approved_by: 1,
        reject_reason: '',
        job_id: 1,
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
        scopes: ['read', 'jobs:write', 'index:request', 'review:read', 'feedback:write', 'feedback:resolve'],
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
    ],
    devPrincipal: {
      // Debug convenience, not a role specimen: dev mode skips authentication,
      // so this identity deliberately carries every scope. Role behavior must
      // be tested with the enforced preview demo names instead.
      id: 1,
      name: 'dev-operator',
      kind: 'human',
      tenant_id: 'default',
      roles: ['developer'],
      scopes: ['read', 'jobs:write', 'index:request', 'index:approve', 'review:read', 'review:write', 'feedback:write', 'feedback:read', 'feedback:resolve', 'admin:keys', 'admin:config'],
    },
    enforcedPrincipal: {
      id: 1,
      name: 'api-operator',
      kind: 'human',
      tenant_id: 'default',
      roles: ['operator'],
      scopes: ['read', 'jobs:write', 'index:request', 'index:approve', 'review:read', 'review:write', 'feedback:write', 'feedback:read', 'feedback:resolve', 'admin:keys', 'admin:config'],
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
        scopes: ['read', 'index:request'],
      },
      {
        id: 12,
        name: 'demo-developer',
        kind: 'human',
        tenant_id: 'default',
        roles: ['developer'],
        scopes: ['read', 'feedback:write', 'feedback:read:own', 'index:request'],
      },
      {
        id: 13,
        name: 'demo-kb-admin',
        kind: 'human',
        tenant_id: 'default',
        roles: ['kb_admin'],
        scopes: ['read', 'review:read', 'review:write', 'feedback:read', 'feedback:resolve', 'index:request', 'index:approve'],
      },
      {
        id: 14,
        name: 'demo-sys-admin',
        kind: 'human',
        tenant_id: 'default',
        roles: ['sys_admin'],
        scopes: ['read', 'ingest:write', 'jobs:write', 'admin:keys', 'admin:config', 'index:request', 'index:approve'],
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
    ],
    quotas: [
      { tenant_id: 'default', principal_id: null, resource: 'http_requests', limit_value: 1000, window_type: 'hour', updated_at: AT },
      { tenant_id: 'default', principal_id: null, resource: 'job_submissions', limit_value: 20, window_type: 'day', updated_at: AT },
    ],
    nextIds: { job: 5, request: 3, feedback: 3, key: 2, source: 100 },
  };
}
