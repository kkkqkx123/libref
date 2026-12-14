// Mock handlers for the retrieval and reading group.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore } from '../store';
import { checkLimit, checkOffset, envelope, fail, paginate } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function catalogFault(): void {
  const fault = faultFor('catalog');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

function textParam(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

export const catalogHandlers: MockRegistry = {
  'GET /catalog': (ctx) => {
    catalogFault();
    const store = getStore();
    const library = textParam(ctx.query.library);
    const ecosystem = textParam(ctx.query.ecosystem);
    if (scenarioIsEmpty()) {
      return library
        ? { items: [], degraded: false, count: 0, kind: 'versions' }
        : { items: [], degraded: false, count: 0, kind: 'libraries' };
    }
    if (!library) {
      const items = store.libraries.filter(
        (row) => !ecosystem || row.ecosystem === ecosystem,
      );
      return { ...envelope(items), kind: 'libraries' };
    }
    const rows = (store.versions[`${ecosystem || 'pypi'}/${library}`] || []).filter(
      (row) => !ecosystem || row.ecosystem === ecosystem,
    );
    return { ...envelope(rows), kind: 'versions' };
  },

  'GET /search': (ctx) => {
    catalogFault();
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 8);
    if (scenarioIsEmpty()) {
      return {
        items: [],
        degraded: false,
        count: 0,
        reasons: [],
        answerable: false,
        answerability: 0,
        cross_lingual: false,
        suggestions: [],
        suggest_error: null,
        debug: null,
      };
    }
    const lowered = query.toLowerCase();
    const matched = getStore().searchItems.filter(
      (item) =>
        item.snippet.toLowerCase().includes(lowered) ||
        (item.title || '').toLowerCase().includes(lowered) ||
        (item.library || '').toLowerCase().includes(lowered) ||
        lowered.split(/\s+/).some((token) => item.snippet.toLowerCase().includes(token)),
    );
    const items = paginate(matched.length > 0 ? matched : getStore().searchItems, limit, 0);
    return {
      items,
      degraded: false,
      count: items.length,
      reasons: [],
      answerable: true,
      answerability: 0.82,
      cross_lingual: false,
      suggestions: [],
      suggest_error: null,
      debug: null,
    };
  },

  'GET /answer': (ctx) => {
    catalogFault();
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    checkLimit(ctx.query.limit, 1, 50, 5);
    const store = getStore();
    return {
      answer: `Mock answer for "${query}": use a shared Client and set an explicit timeout.`,
      citations: store.answerCitations,
      degraded: false,
      reasons: [],
      model: 'mock-llm',
      confidence: 'high',
      cited_ids: store.answerCitations.map((citation) => citation.id),
      debug: null,
    };
  },

  'GET /read': (ctx) => {
    catalogFault();
    const url = textParam(ctx.query.url);
    if (!url) fail(400, 'invalid_argument', 'url must not be empty');
    const mode = textParam(ctx.query.mode) || 'page';
    if (mode !== 'page' && mode !== 'window' && mode !== 'section') {
      fail(400, 'invalid_argument', 'mode must be page, window or section');
    }
    const radius = checkLimit(ctx.query.radius, 0, 20, 1);
    const store = getStore();
    let found: { library: string; version: string } | null = null;
    for (const [key, rows] of Object.entries(store.pages)) {
      if (rows.some((row) => row.url === url)) {
        const [library, version] = key.split('@');
        found = { library, version };
        break;
      }
    }
    if (!found) fail(404, 'page_not_found', `page not found: ${url}`);
    return {
      url,
      content: `# Mock page\n\nContent of ${url} rendered from the mock store.`,
      library: found.library,
      version: found.version,
      title: 'Mock page',
      path: null,
      source_group_id: 'sg-mock',
      center: mode === 'page' ? null : 1,
      radius: mode === 'page' ? radius : radius,
      chunks: 4,
      chunk_details: [
        { chunk_id: 'c-1', span_kind: 'document_range', chunk_index: 0, total_chunks: 4, length: 120, id: 1, url, sort_order: 1 },
      ],
      docs: [],
    };
  },

  'GET /pages': (ctx) => {
    catalogFault();
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    if (!library || !version) fail(400, 'invalid_argument', 'library and version are required');
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const offset = checkOffset(ctx.query.offset);
    const rows = getStore().pages[`${library}@${version}`] || [];
    const items = scenarioIsEmpty() ? [] : paginate(rows, limit, offset);
    return {
      library,
      version,
      total: scenarioIsEmpty() ? 0 : rows.length,
      limit,
      offset,
      items,
    };
  },

  'GET /library-search': (ctx) => {
    catalogFault();
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const items = scenarioIsEmpty()
      ? []
      : paginate(
          getStore().candidates.filter((candidate) =>
            candidate.name.toLowerCase().includes(query.toLowerCase()),
          ),
          limit,
          0,
        );
    return envelope(items);
  },

  'GET /resolve': (ctx) => {
    catalogFault();
    const name = textParam(ctx.query.name).trim();
    if (!name) fail(400, 'invalid_argument', 'name must not be empty');
    const target = textParam(ctx.query.target) || 'docs';
    if (target !== 'docs' && target !== 'repo') {
      fail(400, 'invalid_argument', 'target must be docs or repo');
    }
    const ecosystem = textParam(ctx.query.ecosystem) || 'pypi';
    const lowered = name.toLowerCase();
    const known = getStore().libraries.find((row) => row.name.toLowerCase() === lowered);
    if (!known) fail(404, 'not_found', `no ${target} target for ${name}`);
    return {
      ecosystem,
      name: known.name,
      requested_version: textParam(ctx.query.version) || null,
      version: '0.28.1',
      registry_confirmed: true,
      docs_url: known.docs_url,
      candidates: [known.name],
      homepage: known.homepage,
      repo_url: known.repo_url,
      source: 'registry',
    };
  },

  'GET /web-search': (ctx) => {
    catalogFault();
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const items = scenarioIsEmpty() ? [] : paginate(getStore().candidates, limit, 0);
    return envelope(items);
  },

  'GET /github-search': (ctx) => {
    catalogFault();
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const items = scenarioIsEmpty() ? [] : paginate(getStore().candidates, limit, 0);
    return envelope(items);
  },

  'GET /repo-deps': (ctx) => {
    catalogFault();
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    if (!library || !version) fail(400, 'invalid_argument', 'library and version are required');
    const items = scenarioIsEmpty() ? [] : getStore().dependencies;
    return envelope(items);
  },

  'GET /link-stats': (ctx) => {
    catalogFault();
    checkLimit(ctx.query.limit, 1, 500, 50);
    const url = textParam(ctx.query.url);
    if (url) {
      return {
        kind: 'page',
        url,
        outlinks: 4,
        outlink_external: 1,
        inlinks: 2,
        inlink_sources: ['https://www.python-httpx.org/advanced/'],
      };
    }
    return {
      library: textParam(ctx.query.library) || 'httpx',
      version: textParam(ctx.query.version) || '0.28.1',
      pages_with_edges: 2,
      edges: 6,
      internal_edges: 4,
      external_edges: 2,
      structure_edges: 0,
    };
  },
};
