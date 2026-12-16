// Mock handlers for the retrieval and reading group.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope } from '../store';
import {
  checkLimit,
  checkOffset,
  envelope,
  fail,
  paginate,
  stripTags,
  textParam,
  truthy,
} from '../paging';
import { chunkDocumentId } from '../fixtures';
import { MockFailure, type MockRegistry } from '../index';
import type { MockContext } from '../index';

function catalogFault(): void {
  const fault = faultFor('catalog');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

/** Answer generation is quota-backed: a catalog fault surfaces as a quota refusal there. */
function answerFault(): void {
  const fault = faultFor('catalog');
  if (fault) {
    throw new MockFailure(429, 'quota_exceeded', 'Mock quota fault injection is active', fault.resetAt);
  }
}

interface PageEntry {
  key: string;
  ecosystem: string;
  library: string;
  version: string;
  group: string;
  page: { id: number; url: string; title: string | null; chunks: number };
}

function pageEntries(): PageEntry[] {
  const store = getStore();
  const entries: PageEntry[] = [];
  for (const [key, rows] of Object.entries(store.pages)) {
    const slash = key.indexOf('/');
    const at = key.indexOf('@', slash);
    const ecosystem = key.slice(0, slash);
    const library = key.slice(slash + 1, at);
    const version = key.slice(at + 1);
    for (const page of rows) {
      entries.push({ key, ecosystem, library, version, group: store.pageGroups[key] || '', page });
    }
  }
  return entries;
}

function findPage(ctx: MockContext): PageEntry | null {
  const url = textParam(ctx.query.url);
  const library = textParam(ctx.query.library);
  const version = textParam(ctx.query.version);
  const ecosystem = textParam(ctx.query.ecosystem);
  const entries = pageEntries().filter((entry) => entry.page.url === url);
  return (
    entries.find(
      (entry) =>
        (!library || entry.library === library) &&
        (!version || entry.version === version) &&
        (!ecosystem || entry.ecosystem === ecosystem),
    ) ||
    entries.find((entry) => !library || entry.library === library) ||
    entries[0] ||
    null
  );
}

function versionRow(library: string, version: string, ecosystem: string) {
  const store = getStore();
  for (const [key, rows] of Object.entries(store.versions)) {
    const slash = key.indexOf('/');
    if (key.slice(0, slash) !== ecosystem || key.slice(slash + 1) !== library) continue;
    const row = rows.find((item) => item.version === version);
    if (row) return row;
  }
  return undefined;
}

function isPrerelease(library: string | null, version: string | null, ecosystem: string): boolean {
  if (!library || !version) return false;
  return versionRow(library, version, ecosystem)?.prerelease === true;
}

function chunkLocator(entry: PageEntry, index: number) {
  const total = entry.page.chunks;
  return {
    chunk_id: `c-${chunkDocumentId(entry.page.id, index)}`,
    span_kind: 'document_range',
    chunk_index: index,
    total_chunks: total,
    length: 120 + index * 17,
    id: chunkDocumentId(entry.page.id, index),
    url: entry.page.url,
    sort_order: index + 1,
  };
}

function searchPool(ctx: MockContext) {
  const store = getStore();
  const library = textParam(ctx.query.library);
  const version = textParam(ctx.query.version);
  const ecosystem = textParam(ctx.query.ecosystem);
  const includePrerelease = truthy(ctx.query.include_prerelease);
  const blockType = textParam(ctx.query.block_type);
  return store.searchItems.filter((item) => {
    if (library && item.library !== library) return false;
    if (version && item.version !== version) return false;
    if (ecosystem && item._ecosystem !== ecosystem) return false;
    if (!includePrerelease && isPrerelease(item.library, item.version, item._ecosystem)) return false;
    if (blockType && item._blockType !== blockType) return false;
    if (truthy(ctx.query.exclude_deprecated) && item._deprecated) return false;
    if (truthy(ctx.query.aligned_only) && !item._aligned) return false;
    return true;
  });
}

function queryMatches(query: string, haystacks: Array<string | null | undefined>): boolean {
  const lowered = query.toLowerCase();
  const tokens = lowered.split(/\s+/).filter(Boolean);
  return haystacks.some((text) => {
    const value = (text || '').toLowerCase();
    return value.includes(lowered) || tokens.some((token) => value.includes(token));
  });
}

export const catalogHandlers: MockRegistry = {
  'GET /catalog': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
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
    const rows = (
      store.versions[`${ecosystem || 'pypi'}/${library}`] ||
      Object.values(store.versions).flat().filter((row) => row.ecosystem === (ecosystem || row.ecosystem))
    ).filter(
      (row) => !ecosystem || row.ecosystem === ecosystem,
    );
    // Fall back to any ecosystem when the caller did not pin one.
    const scoped = ecosystem
      ? rows
      : Object.entries(store.versions)
          .filter(([key]) => key.endsWith(`/${library}`))
          .flatMap(([, list]) => list);
    return { ...envelope(scoped), kind: 'versions' };
  },

  'GET /search': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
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
    const pool = searchPool(ctx);
    const matched = pool.filter((item) =>
      queryMatches(query, [item.snippet, item.title, item.library]),
    );
    const items = paginate(matched, limit, 0).map((item) => stripTags(item));
    const scoped = textParam(ctx.query.library) !== '';
    const suggestions = truthy(ctx.query.suggest)
      ? getStore()
          .candidates.filter((candidate) => queryMatches(query, [candidate.name, candidate.description]))
          .slice(0, 3)
      : [];
    return {
      items,
      degraded: matched.length === 0 && scoped,
      count: items.length,
      reasons: matched.length === 0 && scoped ? ['no_evidence_in_scope'] : [],
      answerable: matched.length > 0,
      answerability: matched.length > 0 ? 0.82 : 0,
      cross_lingual: false,
      suggestions,
      suggest_error: null,
      debug: truthy(ctx.query.debug) ? { matched: matched.length, preset: String(ctx.query.preset || 'balanced') } : null,
    };
  },

  'GET /answer': (ctx) => {
    answerFault();
    requireScope(ctx, 'read');
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 50, 5);
    if (scenarioIsEmpty()) {
      return {
        answer: '',
        citations: [],
        degraded: true,
        reasons: ['no_evidence_in_scope'],
        model: 'mock-llm',
        confidence: 'low',
        cited_ids: [],
        debug: null,
      };
    }
    const pool = searchPool(ctx);
    const matched = pool.filter((item) =>
      queryMatches(query, [item.snippet, item.title, item.library]),
    );
    const source = matched.length > 0 ? matched : pool;
    const citations = source.slice(0, limit).map((item) => ({
      url: item.url,
      title: item.title,
      id: item.id,
      library: item.library,
      version: item.version,
      source_group_id: item.source_group_id,
      chunk_id: item.chunk_id,
      page_id: item.page_id,
      sort_order: item.sort_order,
    }));
    const grounded = citations.length > 0;
    return {
      answer: grounded
        ? `Mock answer for "${query}": use a shared Client and set an explicit timeout.`
        : '',
      citations,
      degraded: !grounded,
      reasons: grounded ? [] : ['no_evidence_in_scope'],
      model: 'mock-llm',
      confidence: grounded ? 'high' : 'low',
      cited_ids: citations.map((citation) => citation.id),
      debug: null,
    };
  },

  'GET /read': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const url = textParam(ctx.query.url);
    if (!url) fail(400, 'invalid_argument', 'url must not be empty');
    const mode = textParam(ctx.query.mode) || 'page';
    if (mode !== 'page' && mode !== 'window' && mode !== 'section') {
      fail(400, 'invalid_argument', 'mode must be page, window or section');
    }
    const radius = checkLimit(ctx.query.radius, 0, 20, 1);
    if (scenarioIsEmpty()) fail(404, 'page_not_found', `page not found: ${url}`);
    const found = findPage(ctx);
    if (!found) fail(404, 'page_not_found', `page not found: ${url}`);
    const entry = found;
    const total = entry.page.chunks;
    const content = `# ${entry.page.title || 'Mock page'}\n\nContent of ${url} rendered from the mock store.`;
    if (mode === 'window') {
      const rawOrder = ctx.query.sort_order;
      if (rawOrder === undefined || rawOrder === null || rawOrder === '') {
        fail(400, 'invalid_argument', 'window mode requires sort_order');
      }
      const center = Math.min(total, Math.max(1, Number(rawOrder) || 1));
      const lo = Math.max(1, center - radius);
      const hi = Math.min(total, center + radius);
      const docs = Array.from({ length: hi - lo + 1 }, (_, i) => chunkLocator(entry, lo - 1 + i));
      return {
        url,
        content,
        library: entry.library,
        version: entry.version,
        title: entry.page.title,
        path: null,
        source_group_id: entry.group,
        center,
        radius,
        chunks: docs.length,
        chunk_details: [],
        docs,
      };
    }
    if (mode === 'section') {
      const group = textParam(ctx.query.source_group_id);
      if (!group) fail(400, 'invalid_argument', 'section mode requires source_group_id');
      if (group !== entry.group) fail(404, 'page_not_found', `section not found: ${group}`);
      return {
        url,
        content,
        library: entry.library,
        version: entry.version,
        title: entry.page.title,
        path: null,
        source_group_id: entry.group,
        center: null,
        radius,
        chunks: total,
        chunk_details: Array.from({ length: total }, (_, i) => chunkLocator(entry, i)),
        docs: [],
      };
    }
    return {
      url,
      content,
      library: entry.library,
      version: entry.version,
      title: entry.page.title,
      path: null,
      source_group_id: entry.group,
      center: null,
      radius,
      chunks: total,
      chunk_details: Array.from({ length: total }, (_, i) => chunkLocator(entry, i)),
      docs: [],
    };
  },

  'GET /pages': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    const ecosystem = textParam(ctx.query.ecosystem);
    if (!library || !version) fail(400, 'invalid_argument', 'library and version are required');
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const offset = checkOffset(ctx.query.offset);
    const store = getStore();
    let rows: (typeof store.pages)[string] = [];
    for (const [key, list] of Object.entries(store.pages)) {
      const slash = key.indexOf('/');
      const at = key.indexOf('@', slash);
      if (key.slice(slash + 1, at) !== library || key.slice(at + 1) !== version) continue;
      if (ecosystem && key.slice(0, slash) !== ecosystem) continue;
      rows = list;
      break;
    }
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
    requireScope(ctx, 'read');
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const ecosystem = textParam(ctx.query.ecosystem);
    const includePrerelease = truthy(ctx.query.include_prerelease);
    const items = scenarioIsEmpty()
      ? []
      : paginate(
          getStore().candidates.filter(
            (candidate) =>
              candidate.name.toLowerCase().includes(query.toLowerCase()) &&
              (!ecosystem || candidate.ecosystem === ecosystem) &&
              (includePrerelease || !isPrerelease(candidate.name, candidate.version, candidate.ecosystem)),
          ),
          limit,
          0,
        );
    return envelope(items);
  },

  'GET /resolve': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const name = textParam(ctx.query.name).trim();
    if (!name) fail(400, 'invalid_argument', 'name must not be empty');
    const target = textParam(ctx.query.target) || 'docs';
    if (target !== 'docs' && target !== 'repo') {
      fail(400, 'invalid_argument', 'target must be docs or repo');
    }
    if (scenarioIsEmpty()) fail(404, 'not_found', `no ${target} target for ${name}`);
    const ecosystem = textParam(ctx.query.ecosystem) || undefined;
    const includePrerelease = truthy(ctx.query.include_prerelease);
    const known = getStore().libraries.find(
      (row) =>
        row.name.toLowerCase() === name.toLowerCase() &&
        (!ecosystem || row.ecosystem === ecosystem),
    );
    if (!known) fail(404, 'not_found', `no ${target} target for ${name}`);
    const versions = getStore().versions[`${known.ecosystem}/${known.name}`] || [];
    const requested = textParam(ctx.query.version);
    let chosen = requested
      ? versions.find((row) => row.version === requested)
      : versions.find((row) => !row.prerelease) ||
        (includePrerelease ? versions[0] : undefined);
    if (chosen && chosen.prerelease && !includePrerelease && !requested) {
      chosen = undefined;
    }
    if (chosen && chosen.prerelease && !includePrerelease && requested) {
      fail(404, 'not_found', `no ${target} target for ${name}@${requested}`);
    }
    if (!chosen) fail(404, 'not_found', `no ${target} target for ${name}`);
    return {
      ecosystem: known.ecosystem,
      name: known.name,
      requested_version: requested || null,
      version: chosen.version,
      registry_confirmed: chosen.registry_confirmed,
      docs_url: known.docs_url,
      candidates: [known.name],
      homepage: known.homepage,
      repo_url: known.repo_url,
      source: known.resolved_from || 'explicit',
    };
  },

  'GET /web-search': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const items = scenarioIsEmpty()
      ? []
      : paginate(
          getStore()
            .candidates.filter((candidate) => queryMatches(query, [candidate.name, candidate.description]))
            .map((candidate) => ({ ...candidate, source: 'web' })),
          limit,
          0,
        );
    return envelope(items);
  },

  'GET /github-search': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const query = textParam(ctx.query.query).trim();
    if (!query) fail(400, 'invalid_argument', 'query must not be empty');
    const limit = checkLimit(ctx.query.limit, 1, 100, 10);
    const items = scenarioIsEmpty()
      ? []
      : paginate(
          getStore()
            .candidates.filter((candidate) => queryMatches(query, [candidate.name, candidate.description]))
            .map((candidate) => ({ ...candidate, source: 'github' })),
          limit,
          0,
        );
    return envelope(items);
  },

  'GET /repo-deps': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    const ecosystem = textParam(ctx.query.ecosystem);
    const depEcosystem = textParam(ctx.query.dep_ecosystem);
    if (!library || !version) fail(400, 'invalid_argument', 'library and version are required');
    if (scenarioIsEmpty()) return envelope([]);
    const store = getStore();
    let rows: (typeof store.dependencies)[string] = [];
    for (const [key, list] of Object.entries(store.dependencies)) {
      const slash = key.indexOf('/');
      const at = key.indexOf('@', slash);
      if (key.slice(slash + 1, at) !== library || key.slice(at + 1) !== version) continue;
      if (ecosystem && key.slice(0, slash) !== ecosystem) continue;
      rows = list;
      break;
    }
    return envelope(rows.filter((row) => !depEcosystem || row.ecosystem === depEcosystem));
  },

  'GET /link-stats': (ctx) => {
    catalogFault();
    requireScope(ctx, 'read');
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    const ecosystem = textParam(ctx.query.ecosystem);
    const url = textParam(ctx.query.url);
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (!library || !version) {
      fail(400, 'invalid_argument', 'library and version are required');
    }
    if (url) {
      const entry = findPage({ ...ctx, query: { ...ctx.query, url } });
      const inlinks = entry ? Math.max(0, entry.page.id % 3) : 0;
      return {
        kind: 'page',
        url,
        outlinks: entry ? entry.page.chunks : 0,
        outlink_external: entry ? 1 : 0,
        inlinks,
        inlink_sources: inlinks > 0 ? ['https://www.python-httpx.org/advanced/'] : [],
      };
    }
    const pages = pageEntries().filter(
      (entry) =>
        entry.library === library &&
        entry.version === version &&
        (!ecosystem || entry.ecosystem === ecosystem),
    );
    if (scenarioIsEmpty()) {
      return {
        kind: 'version',
        summary: { library, version, pages_with_edges: 0, edges: 0, internal_edges: 0, external_edges: 0, structure_edges: 0 },
        items: [],
      };
    }
    const internal = Math.max(0, pages.length - 1);
    const external = pages.length > 0 ? 1 : 0;
    const items = [...pages]
      .sort((a, b) => b.page.chunks - a.page.chunks)
      .slice(0, limit)
      .map((entry, index) => ({ url: entry.page.url, inlinks: Math.max(0, pages.length - index) }));
    return {
      kind: 'version',
      summary: {
        library,
        version,
        pages_with_edges: pages.length,
        edges: internal + external,
        internal_edges: internal,
        external_edges: external,
        structure_edges: 0,
      },
      items,
    };
  },
};

