// Mock handlers for the six insight views plus graph and mining health.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore } from '../store';
import { checkLimit, checkOffset, envelope, fail, paginate } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function insightFault(): void {
  const fault = faultFor('insight');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

function textParam(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

export const insightsHandlers: MockRegistry = {
  'GET /api-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'usage';
    if (view !== 'usage' && view !== 'related' && view !== 'args' && view !== 'common') {
      fail(400, 'invalid_argument', `unknown api-insight view: ${view}`);
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) {
      return view === 'args'
        ? { items: [], degraded: false, count: 0, view: 'args' }
        : { items: [], degraded: false, count: 0, view };
    }
    const store = getStore();
    if (view === 'args') {
      return { ...envelope(paginate(store.apiArgs, limit, 0)), view: 'args' };
    }
    const api = textParam(ctx.query.api);
    const rows = store.apiRanks.filter((row) => !api || row.api.includes(api));
    return { ...envelope(paginate(rows, limit, 0)), view };
  },

  'GET /call-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'callee';
    if (view !== 'callee' && view !== 'caller' && view !== 'file') {
      fail(400, 'invalid_argument', `unknown call-insight view: ${view}`);
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const api = textParam(ctx.query.api);
    const rows = getStore().callRows.filter(
      (row) => !api || row.callee.includes(api) || (row.caller || '').includes(api),
    );
    return { ...envelope(paginate(rows, limit, offset)), view };
  },

  'GET /symbol-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'detail';
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    if (view === 'signature' || view === 'resolve') {
      const rows = scenarioIsEmpty()
        ? []
        : [{ api: 'httpx.get', kind: 'function', signature: 'get(url, *, params=None)', params: ['url'], return_type: 'Response', short: 'get(url)' }];
      return { items: rows, degraded: false, count: rows.length, view };
    }
    if (view !== 'detail' && view !== 'file' && view !== 'children') {
      fail(400, 'invalid_argument', `unknown symbol-insight view: ${view}`);
    }
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const api = textParam(ctx.query.api);
    const rows = getStore().symbolRows.filter(
      (row) => !api || row.qualified_name.includes(api),
    );
    return { ...envelope(paginate(rows, limit, offset)), view };
  },

  'GET /import-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'importers';
    if (view !== 'importers' && view !== 'imports') {
      fail(400, 'invalid_argument', `unknown import-insight view: ${view}`);
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const rows = paginate(getStore().importRows, limit, offset);
    return { ...envelope(rows), view };
  },

  'GET /pattern-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'patterns';
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const store = getStore();
    switch (view) {
      case 'patterns':
        return { ...envelope(paginate(store.patternRows, limit, 0)), view };
      case 'evidence':
        return { ...envelope(paginate(store.evidenceRows, limit, 0)), view };
      case 'facets':
        return { ...envelope(paginate(store.facetRows, limit, 0)), view };
      case 'snippets':
        return {
          ...envelope(
            store.evidenceRows.map((row) => ({
              caller_file: row.caller_file,
              caller: row.caller,
              snippet: row.snippet,
              rendered: row.rendered,
            })),
          ),
          view,
        };
      case 'health':
        return {
          ...envelope([
            {
              patterns: 2,
              total_support: 23,
              reusability: 0.61,
              diversity: 0.44,
              clusters: 1,
              resolve_kinds: { import: 61 },
              confidence: { EXTRACTED: 61 },
              unresolved_rate: 0.05,
              caller_link_rate: 0.9,
              signature_missing_rate: 0.1,
            },
          ]),
          view,
        };
      case 'diagnostics':
        return {
          ...envelope([
            {
              resolve_kinds: { import: 61, attribute: 12 },
              confidence: { EXTRACTED: 61 },
              unresolved_rate: 0.05,
              caller_link_rate: 0.9,
              signature_missing_rate: 0.1,
              caller_edges: null,
              target_status: { indexed: 3 },
              prefix_candidate_rate: 0.2,
              relations: null,
              macro_coverage: null,
              parse_rates: null,
              probe_consistency: null,
              facet_counts: null,
            },
          ]),
          view,
        };
      case 'tree':
      case 'clusters':
      case 'labels':
      case 'cluster_labels':
        return {
          ...envelope([{ members: ['httpx.get', 'response.raise_for_status'], size: 2, representative: 'httpx.get' }]),
          view,
        };
      case 'facet_metrics':
      case 'feature_summary':
        return {
          ...envelope([{ facet: 'ecosystem', value: 'pypi', calls: 73, scopes: 16 }]),
          view,
        };
      case 'drift':
        return { ...envelope([]), view };
      default:
        fail(400, 'invalid_argument', `unknown pattern-insight view: ${view}`);
    }
    return { items: [], degraded: false, count: 0, view };
  },

  'GET /doc-insight': (ctx) => {
    insightFault();
    const view = textParam(ctx.query.view) || 'links';
    if (view !== 'features' && view !== 'links' && view !== 'coverage' && view !== 'consistency') {
      fail(400, 'invalid_argument', `unknown doc-insight view: ${view}`);
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const rows: Record<string, unknown>[] = [
      { api: 'httpx.get', pattern: 'fetch-then-check', feature_nodes: ['timeout'], document_id: 1 },
      { api: 'httpx.Client', pattern: 'client-reuse', feature_nodes: ['pooling'], document_id: 2 },
    ];
    return { ...envelope(paginate(rows, limit, 0)), view };
  },

  'GET /mining-health': (ctx) => {
    insightFault();
    void ctx;
    return {
      patterns: 2,
      total_support: 23,
      reusability: 0.61,
      diversity: 0.44,
      clusters: 1,
    };
  },

  'GET /mining-diagnostics': (ctx) => {
    insightFault();
    void ctx;
    return {
      resolve_kinds: { import: 61, attribute: 12 },
      confidence: { EXTRACTED: 61 },
      unresolved_rate: 0.05,
      caller_link_rate: 0.9,
      signature_missing_rate: 0.1,
      caller_edges: null,
      target_status: { indexed: 3 },
      prefix_candidate_rate: 0.2,
      relations: null,
      macro_coverage: null,
      parse_rates: null,
      probe_consistency: null,
      facet_counts: null,
    };
  },

  'GET /graph': (ctx) => {
    insightFault();
    const entity = textParam(ctx.query.entity).trim();
    if (!entity) fail(400, 'invalid_argument', 'entity must not be empty');
    const mode = textParam(ctx.query.mode) || 'neighbors';
    const store = getStore();
    const seed = store.graphNodes.find((node) => node.label.includes(entity)) || store.graphNodes[0];
    if (scenarioIsEmpty()) {
      return { mode, seed, target: null, found: true, nodes: [seed], edges: [], truncated: false, documents: [] };
    }
    return {
      mode,
      seed,
      target: null,
      found: true,
      nodes: store.graphNodes,
      edges: store.graphEdges,
      truncated: false,
      library: textParam(ctx.query.library) || null,
      version: textParam(ctx.query.version) || null,
      profile: textParam(ctx.query.profile) || null,
      tenant_id: null,
      usage: null,
      documents: store.graphNodes.filter((node) => node.kind === 'document'),
      debug: null,
    };
  },
};

