// Mock handlers for the six insight views plus graph and mining health.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope } from '../store';
import {
  checkLimit,
  checkOffset,
  envelope,
  fail,
  listParam,
  numParam,
  paginate,
  stripAll,
  stripTags,
  textParam,
  truthy,
} from '../paging';
import { MockFailure, type MockContext, type MockRegistry } from '../index';
import type { ScopeTag } from '../fixtures';

function insightFault(): void {
  const fault = faultFor('insight');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

function scopeOf(ctx: MockContext) {
  return {
    library: textParam(ctx.query.library),
    version: textParam(ctx.query.version),
    ecosystem: textParam(ctx.query.ecosystem),
    profile: textParam(ctx.query.profile),
  };
}

function matchesScope(row: ScopeTag, ctx: MockContext): boolean {
  const scope = scopeOf(ctx);
  if (scope.library && row._library !== scope.library) return false;
  if (scope.version && row._version !== scope.version) return false;
  if (scope.ecosystem && row._ecosystem !== scope.ecosystem) return false;
  if (scope.profile && row._profile !== scope.profile) return false;
  return true;
}

function scoped<T extends ScopeTag>(rows: T[], ctx: MockContext): T[] {
  return rows.filter((row) => matchesScope(row, ctx));
}

function looksFuzzy(value: string | undefined): boolean {
  if (!value) return false;
  if (!value.trim()) return true;
  if (/\s/.test(value)) return true;
  if (/[^\x00-\x7f]/.test(value)) return true;
  return value.length > 120;
}

function checkExact(value: string | undefined, view: string): void {
  if (looksFuzzy(value)) {
    fail(400, 'invalid_argument', `${view} view requires an exact qualified name`);
  }
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

interface DerivedHealth {
  patterns: number;
  total_support: number;
  reusability: number;
  diversity: number;
  clusters: number;
  resolve_kinds: Record<string, number>;
  confidence: Record<string, number>;
  unresolved_rate: number;
  caller_link_rate: number;
  signature_missing_rate: number;
  facet_counts: Record<string, number>;
}

function countBy<T>(rows: T[], keyOf: (row: T) => string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const row of rows) {
    const key = keyOf(row);
    out[key] = (out[key] || 0) + 1;
  }
  return out;
}

function derivedHealth(ctx: MockContext): DerivedHealth {
  const store = getStore();
  const patterns = scoped(store.patternRows, ctx);
  const calls = scoped(store.callRows, ctx);
  const symbols = scoped(store.symbolRows, ctx);
  const totalSupport = patterns.reduce((sum, row) => sum + row.support, 0);
  const firsts = new Set(patterns.map((row) => row.pattern[0] || ''));
  const total = calls.length || 1;
  return {
    patterns: patterns.length,
    total_support: totalSupport,
    reusability: patterns.length
      ? round2(patterns.filter((row) => row.support >= 10).length / patterns.length)
      : 0,
    diversity: patterns.length ? round2(firsts.size / patterns.length) : 0,
    clusters: scoped(store.clusterRows, ctx).length,
    resolve_kinds: countBy(calls, (row) => row.resolve_kind),
    confidence: countBy(calls, (row) => row.confidence),
    unresolved_rate: round2(calls.filter((row) => row.confidence === 'AMBIGUOUS').length / total),
    caller_link_rate: round2(calls.filter((row) => row.caller).length / total),
    signature_missing_rate: symbols.length
      ? round2(symbols.filter((row) => !row.has_doc).length / symbols.length)
      : 0,
    facet_counts: countBy(calls, (row) => row._ecosystem),
  };
}

function derivedDiagnostics(ctx: MockContext) {
  const store = getStore();
  const patterns = scoped(store.patternRows, ctx);
  const health = derivedHealth(ctx);
  return {
    resolve_kinds: health.resolve_kinds,
    confidence: health.confidence,
    unresolved_rate: health.unresolved_rate,
    caller_link_rate: health.caller_link_rate,
    signature_missing_rate: health.signature_missing_rate,
    caller_edges: null,
    target_status: { indexed: scoped(store.callRows, ctx).length },
    prefix_candidate_rate: patterns.length
      ? round2(patterns.filter((row) => row.pattern.length > 1).length / patterns.length)
      : 0,
    relations: null,
    macro_coverage: {},
    parse_rates: {},
    probe_consistency: {},
    facet_counts: health.facet_counts,
    mining_input: {},
  };
}

function derivedFacetRows(ctx: MockContext) {
  const calls = scoped(getStore().callRows, ctx);
  const rows: Array<{ facet: string; value: string; calls: number; scopes: number }> = [];
  const group = (facet: string, keyOf: (row: (typeof calls)[number]) => string) => {
    const byValue = new Map<string, Set<string>>();
    for (const call of calls) {
      const value = keyOf(call);
      if (!byValue.has(value)) byValue.set(value, new Set());
      byValue.get(value)?.add(call.caller_file);
    }
    for (const [value, files] of [...byValue.entries()].sort()) {
      rows.push({
        facet,
        value,
        calls: calls.filter((call) => keyOf(call) === value).length,
        scopes: files.size,
      });
    }
  };
  group('ecosystem', (row) => row._ecosystem);
  group('confidence', (row) => row.confidence);
  group('resolve_kind', (row) => row.resolve_kind);
  return rows;
}

function sameSequence(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((item, index) => item === b[index]);
}

function containsAll(haystack: string[], needles: string[]): boolean {
  return needles.every((needle) => haystack.includes(needle));
}

export const insightsHandlers: MockRegistry = {
  'GET /api-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'usage';
    if (view !== 'usage' && view !== 'related' && view !== 'args' && view !== 'common') {
      fail(400, 'invalid_argument', `unknown api-insight view: ${view}`);
    }
    const api = textParam(ctx.query.api) || undefined;
    const apis = listParam(ctx.query.apis);
    if ((view === 'related' || view === 'args') && !api) {
      fail(400, 'invalid_argument', `${view} view requires api`);
    }
    if (view === 'common' && !api && apis.length === 0) {
      fail(400, 'invalid_argument', 'common view requires api or apis');
    }
    checkExact(api, view);
    for (const candidate of apis) checkExact(candidate, view);
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) {
      return { items: [], degraded: false, count: 0, view };
    }
    const store = getStore();
    if (view === 'args') {
      const minArgs = numParam(ctx.query.min_args);
      const maxArgs = numParam(ctx.query.max_args);
      const rows = scoped(store.apiArgs, ctx).filter((row) => {
        if (api && row._api !== api) return false;
        const argc = Object.keys(row.args as object).length;
        if (!Number.isNaN(minArgs) && argc < minArgs) return false;
        if (!Number.isNaN(maxArgs) && argc > maxArgs) return false;
        return true;
      });
      return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
    }
    let rows = scoped(store.apiRanks, ctx);
    if (view === 'usage') {
      if (api) rows = rows.filter((row) => row.api === api);
      if (apis.length > 0) rows = rows.filter((row) => apis.includes(row.api));
    } else if (view === 'related') {
      rows = rows.filter((row) => row.api !== api).sort((a, b) => b.calls - a.calls);
    } else {
      const wanted = [...apis, ...(api ? [api] : [])];
      rows = rows.filter((row) => wanted.includes(row.api));
    }
    return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
  },

  'GET /call-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'callee';
    if (view !== 'callee' && view !== 'caller' && view !== 'file') {
      fail(400, 'invalid_argument', `unknown call-insight view: ${view}`);
    }
    const api = textParam(ctx.query.api) || undefined;
    if (!api) fail(400, 'invalid_argument', `${view} view requires api`);
    checkExact(api, view);
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const includeAmbiguous = truthy(ctx.query.include_ambiguous);
    const resolveKinds = listParam(ctx.query.resolve_kinds);
    const relationKinds = listParam(ctx.query.relation_kinds);
    const minArgs = numParam(ctx.query.min_args);
    const maxArgs = numParam(ctx.query.max_args);
    const rows = scoped(getStore().callRows, ctx).filter((row) => {
      if (view === 'callee' && row.callee !== api) return false;
      if (view === 'caller' && row.caller !== api) return false;
      if (view === 'file' && row.caller_file !== api) return false;
      if (!includeAmbiguous && row.confidence === 'AMBIGUOUS') return false;
      if (resolveKinds.length > 0 && !resolveKinds.includes(row.resolve_kind)) return false;
      if (relationKinds.length > 0 && !relationKinds.includes(row._relationKind)) return false;
      if (!Number.isNaN(minArgs) && row.argument_count < minArgs) return false;
      if (!Number.isNaN(maxArgs) && row.argument_count > maxArgs) return false;
      return true;
    });
    return { ...envelope(paginate(stripAll(rows), limit, offset)), view };
  },

  'GET /symbol-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'detail';
    const api = textParam(ctx.query.api) || undefined;
    const apis = listParam(ctx.query.apis);
    if (view === 'detail' && !api && apis.length === 0) {
      fail(400, 'invalid_argument', 'detail view requires api or apis');
    }
    if (view === 'resolve' && !api) {
      fail(400, 'invalid_argument', 'resolve view requires api as query text');
    }
    if ((view === 'file' || view === 'children' || view === 'signature' || view === 'resolve') && !api) {
      fail(400, 'invalid_argument', `${view} view requires api`);
    }
    if (view !== 'detail' && view !== 'file' && view !== 'children' && view !== 'signature' && view !== 'resolve') {
      fail(400, 'invalid_argument', `unknown symbol-insight view: ${view}`);
    }
    if (view !== 'resolve') {
      checkExact(api, view);
      for (const candidate of apis) checkExact(candidate, view);
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    const symbols = scoped(getStore().symbolRows, ctx);
    if (view === 'resolve') {
      const needle = (api || '').toLowerCase();
      const rank = (name: string): number => {
        if (name === api) return 0;
        if (name.endsWith(`.${api?.split('.').pop()}`)) return 1;
        if (name.toLowerCase().includes(needle)) return 2;
        return 3;
      };
      const rows = symbols
        .filter((row) => row.qualified_name.toLowerCase().includes(needle))
        .sort((a, b) => rank(a.qualified_name) - rank(b.qualified_name))
        .map((row) => ({
          qualified_name: row.qualified_name,
          kind: row.kind,
          file: row.file,
          match: rank(row.qualified_name) === 0 ? 'exact' : 'substring',
        }));
      return {
        ...envelope(scenarioIsEmpty() ? [] : paginate(rows, limit, offset)),
        view,
      };
    }
    if (view === 'signature') {
      const rows = symbols
        .filter((row) => row.qualified_name === api)
        .map((row) => ({
          api: row.qualified_name,
          kind: row.kind,
          signature: row.signature,
          params: row.params,
          return_type: row.return_type,
          short: `${row.qualified_name.split('.').pop()}(${row.params.join(', ')})`,
        }));
      return {
        ...envelope(scenarioIsEmpty() ? [] : paginate(rows, limit, offset)),
        view,
      };
    }
    let rows = symbols;
    if (view === 'detail') {
      const wanted = [...apis, ...(api ? [api] : [])];
      rows = rows.filter((row) => wanted.includes(row.qualified_name));
    } else if (view === 'file') {
      rows = rows.filter((row) => row.file === api);
    } else if (view === 'children') {
      rows = rows.filter((row) => row.qualified_name.startsWith(`${api}.`));
    }
    return {
      ...envelope(scenarioIsEmpty() ? [] : paginate(stripAll(rows), limit, offset)),
      view,
    };
  },

  'GET /import-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'importers';
    if (view !== 'importers' && view !== 'imports') {
      fail(400, 'invalid_argument', `unknown import-insight view: ${view}`);
    }
    const api = textParam(ctx.query.api) || undefined;
    if (!api) fail(400, 'invalid_argument', `${view} view requires api`);
    checkExact(api, view);
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const offset = checkOffset(ctx.query.offset);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const rows = scoped(getStore().importRows, ctx).filter((row) =>
      view === 'importers' ? row.target === api : row.importer_file === api,
    );
    return { ...envelope(paginate(stripAll(rows), limit, offset)), view };
  },

  'GET /pattern-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'patterns';
    const pattern = listParam(ctx.query.pattern);
    const facet = textParam(ctx.query.facet);
    const facetValue = textParam(ctx.query.value);
    if ((view === 'evidence' || view === 'snippets') && pattern.length === 0) {
      fail(400, 'invalid_argument', `${view} view requires a non-empty pattern`);
    }
    if (view === 'facet_metrics' && (!facet || !facetValue)) {
      fail(400, 'invalid_argument', 'facet_metrics view requires facet and value');
    }
    if (view === 'drift' && !textParam(ctx.query.compare_profile)) {
      fail(400, 'invalid_argument', 'drift view requires compare_profile');
    }
    const KNOWN = [
      'patterns', 'evidence', 'tree', 'clusters', 'health', 'diagnostics', 'labels',
      'snippets', 'facets', 'facet_metrics', 'feature_summary', 'cluster_labels', 'drift',
    ];
    if (!KNOWN.includes(view)) fail(400, 'invalid_argument', `unknown pattern-insight view: ${view}`);
    for (const member of pattern) checkExact(member, view);
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const store = getStore();
    const containing = listParam(ctx.query.containing);
    const prefix = textParam(ctx.query.prefix);
    const api = textParam(ctx.query.api);
    const minSupport = numParam(ctx.query.min_support);
    const maxSupport = numParam(ctx.query.max_support);
    const minLen = numParam(ctx.query.min_len);
    const maxLen = numParam(ctx.query.max_len);
    switch (view) {
      case 'patterns': {
        const rows = scoped(store.patternRows, ctx).filter((row) => {
          if (pattern.length > 0 && !sameSequence(row.pattern, pattern)) return false;
          if (containing.length > 0 && !containsAll(row.pattern, containing)) return false;
          if (prefix && !(row.pattern[0] || '').startsWith(prefix)) return false;
          if (api && !row.pattern.includes(api)) return false;
          if (!Number.isNaN(minSupport) && row.support < minSupport) return false;
          if (!Number.isNaN(maxSupport) && row.support > maxSupport) return false;
          if (!Number.isNaN(minLen) && row.pattern.length < minLen) return false;
          if (!Number.isNaN(maxLen) && row.pattern.length > maxLen) return false;
          return true;
        });
        return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
      }
      case 'evidence':
      case 'snippets': {
        const file = textParam(ctx.query.file);
        const confidences = listParam(ctx.query.confidence);
        const filtered = scoped(store.evidenceRows, ctx).filter((row) => {
          if (pattern.length > 0 && !containsAll(row._pattern, pattern)) return false;
          if (file && row.caller_file !== file) return false;
          if (
            confidences.length > 0 &&
            !row.calls.some((call) => confidences.includes(call.confidence || ''))
          ) {
            return false;
          }
          return true;
        });
        if (view === 'snippets') {
          return {
            ...envelope(
              paginate(
                filtered.map((row) => ({
                  caller_file: row.caller_file,
                  caller: row.caller,
                  snippet: row.snippet,
                  rendered: row.rendered,
                })),
                limit,
                0,
              ),
            ),
            view,
          };
        }
        return { ...envelope(paginate(stripAll(filtered), limit, 0)), view };
      }
      case 'tree':
        return { ...envelope(paginate(stripAll(scoped(store.treeRows, ctx)), limit, 0)), view };
      case 'clusters':
        return { ...envelope(paginate(stripAll(scoped(store.clusterRows, ctx)), limit, 0)), view };
      case 'labels': {
        const category = textParam(ctx.query.category);
        const workflow = textParam(ctx.query.workflow);
        const rows = scoped(store.labelRows, ctx).filter((row) => {
          if (pattern.length > 0 && !sameSequence(row.pattern, pattern)) return false;
          if (category && !row.category_path.includes(category)) return false;
          if (workflow && row.workflow !== workflow) return false;
          return true;
        });
        return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
      }
      case 'cluster_labels': {
        const category = textParam(ctx.query.category);
        const workflow = textParam(ctx.query.workflow);
        const rows = scoped(store.clusterLabelRows, ctx).filter((row) => {
          if (category && !row.category_path.includes(category)) return false;
          if (workflow && row.workflow !== workflow) return false;
          return true;
        });
        return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
      }
      case 'health':
        return { ...envelope([{ ...derivedHealth(ctx), facet_counts: derivedHealth(ctx).facet_counts }]), view };
      case 'diagnostics':
        return { ...envelope([derivedDiagnostics(ctx)]), view };
      case 'facets':
        return { ...envelope(paginate(derivedFacetRows(ctx), limit, 0)), view };
      case 'facet_metrics': {
        const facets = derivedFacetRows(ctx);
        const total = facets.reduce((sum, row) => sum + row.calls, 0) || 1;
        const metrics = facets
          .filter((row) => row.facet === facet && row.value === facetValue)
          .map((row) => ({
            ...row,
            coverage: round2(row.calls / total),
            concentration: round2(row.calls / total),
            lift: null,
          }));
        return { ...envelope(metrics), view };
      }
      case 'feature_summary': {
        const facets = derivedFacetRows(ctx);
        const grouped: Record<string, Record<string, number>> = {};
        for (const row of facets) {
          grouped[row.facet] = grouped[row.facet] || {};
          grouped[row.facet][row.value] = row.calls;
        }
        const health = derivedHealth(ctx);
        return {
          ...envelope([
            {
              facets: grouped,
              patterns: health.patterns,
              total_support: health.total_support,
              reusability: health.reusability,
              diversity: health.diversity,
            },
          ]),
          view,
        };
      }
      case 'drift':
        return { ...envelope(paginate(stripAll(scoped(store.driftRows, ctx)), limit, 0)), view };
      default:
        return fail(400, 'invalid_argument', `unknown pattern-insight view: ${view}`);
    }
  },

  'GET /doc-insight': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const view = textParam(ctx.query.view) || 'links';
    if (view !== 'features' && view !== 'links' && view !== 'coverage' && view !== 'consistency') {
      fail(400, 'invalid_argument', `unknown doc-insight view: ${view}`);
    }
    const library = textParam(ctx.query.library);
    const version = textParam(ctx.query.version);
    if (!library || !version) {
      fail(400, 'invalid_argument', 'library and version are required');
    }
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    if (scenarioIsEmpty()) return { items: [], degraded: false, count: 0, view };
    const documentId = numParam(ctx.query.document_id);
    const facet = textParam(ctx.query.facet);
    const api = textParam(ctx.query.api);
    const pattern = textParam(ctx.query.pattern);
    const verdict = textParam(ctx.query.verdict);
    const blockType = textParam(ctx.query.block_type);
    const rows = scoped(getStore().docInsight[view], ctx).filter((row) => {
      if (!Number.isNaN(documentId) && row.document_id !== documentId) return false;
      if (view === 'features') {
        if (facet && row.facet !== facet) return false;
        if (blockType && row.kind !== blockType) return false;
      }
      if (view === 'links' && api && row.api !== api) return false;
      if (view === 'coverage' && pattern) {
        const members = Array.isArray(row.pattern) ? row.pattern : [];
        if (row.pattern_hash !== pattern && !members.includes(pattern)) return false;
      }
      if (view === 'consistency') {
        if (facet && row.facet !== facet) return false;
        if (verdict && row.verdict !== verdict) return false;
      }
      return true;
    });
    return { ...envelope(paginate(stripAll(rows), limit, 0)), view };
  },

  'GET /mining-health': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    if (scenarioIsEmpty()) {
      return { patterns: 0, total_support: 0, reusability: 0, diversity: 0, clusters: 0 };
    }
    const health = derivedHealth(ctx);
    return {
      patterns: health.patterns,
      total_support: health.total_support,
      reusability: health.reusability,
      diversity: health.diversity,
      clusters: health.clusters,
    };
  },

  'GET /mining-diagnostics': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    if (scenarioIsEmpty()) {
      return {
        resolve_kinds: {},
        confidence: {},
        unresolved_rate: 0,
        caller_link_rate: 0,
        signature_missing_rate: 0,
        caller_edges: null,
        target_status: {},
        prefix_candidate_rate: 0,
        relations: null,
        macro_coverage: {},
        parse_rates: {},
        probe_consistency: {},
        facet_counts: {},
        mining_input: {},
      };
    }
    return derivedDiagnostics(ctx);
  },

  'GET /graph': (ctx) => {
    insightFault();
    requireScope(ctx, 'read');
    const entity = textParam(ctx.query.entity).trim();
    if (!entity) fail(400, 'invalid_argument', 'entity must not be empty');
    const mode = textParam(ctx.query.mode) || 'neighbors';
    if (!['neighbors', 'path', 'usage', 'community', 'impact'].includes(mode)) {
      fail(400, 'invalid_argument', `unknown graph mode: ${mode}`);
    }
    const store = getStore();
    const includeAmbiguous = truthy(ctx.query.include_ambiguous);
    const relationTypes = listParam(ctx.query.relation_types);
    const nodes = scoped(store.graphNodes, ctx);
    const edges = scoped(store.graphEdges, ctx).filter((edge) => {
      if (!includeAmbiguous && edge.confidence === 'AMBIGUOUS') return false;
      if (relationTypes.length > 0 && !relationTypes.includes(edge.relation)) return false;
      return true;
    });
    const seedTagged =
      nodes.find((node) => node.label === entity) ||
      nodes.find((node) => node.label.includes(entity));
    const seed = seedTagged
      ? stripTags(seedTagged)
      : {
          id: `unknown:${entity}`,
          label: entity,
          kind: 'unknown',
          source_table: '',
          confidence: '',
          evidence_ref: '',
          weight: 0,
          url: '',
          path: '',
          file: '',
        };
    const targetName = textParam(ctx.query.target);
    const targetTagged = targetName
      ? nodes.find((node) => node.label === targetName) || nodes.find((node) => node.label.includes(targetName))
      : undefined;
    const base = {
      mode,
      seed,
      target: targetTagged ? stripTags(targetTagged) : null,
      library: textParam(ctx.query.library) || null,
      version: textParam(ctx.query.version) || null,
      profile: textParam(ctx.query.profile) || null,
      tenant_id: null,
      debug: null,
    };
    if (scenarioIsEmpty()) {
      return { ...base, found: true, nodes: [seed], edges: [], truncated: false, usage: null, documents: [] };
    }
    if (!seedTagged) {
      return { ...base, found: false, nodes: [seed], edges: [], truncated: false, usage: null, documents: [] };
    }
    const byId = new Map(nodes.map((node) => [node.id, node]));
    const nodeById = (id: string) => byId.get(id);
    const visibleNode = (node: (typeof nodes)[number]) =>
      includeAmbiguous || node.confidence !== 'AMBIGUOUS';
    const finish = (
      pickedNodes: Array<(typeof nodes)[number]>,
      pickedEdges: Array<(typeof edges)[number]>,
      usage: Record<string, number> | null = null,
    ) => {
      const plainNodes = pickedNodes.filter(visibleNode).map((node) => stripTags(node));
      return {
        ...base,
        found: true,
        nodes: plainNodes,
        edges: pickedEdges.map((edge) => stripTags(edge)),
        truncated: false,
        usage,
        documents: plainNodes.filter((node) => node.kind === 'document'),
      };
    };
    if (mode === 'community') {
      const community = nodes.filter(
        (node) => node._library === seedTagged._library && node._ecosystem === seedTagged._ecosystem,
      );
      const ids = new Set(community.map((node) => node.id));
      return finish(community, edges.filter((e) => ids.has(e.source) && ids.has(e.target)));
    }
    if (mode === 'path') {
      if (!targetTagged) {
        return { ...base, found: false, nodes: [seed], edges: [], truncated: false, usage: null, documents: [] };
      }
      const prev = new Map<string, { from: string; edge: (typeof edges)[number] }>();
      const queue = [seedTagged.id];
      const seen = new Set([seedTagged.id]);
      while (queue.length > 0) {
        const current = queue.shift() as string;
        if (current === targetTagged.id) break;
        for (const edge of edges) {
          const next = edge.source === current ? edge.target : edge.target === current ? edge.source : null;
          if (!next || seen.has(next)) continue;
          seen.add(next);
          prev.set(next, { from: current, edge });
          queue.push(next);
        }
      }
      if (!seen.has(targetTagged.id)) {
        return { ...base, found: false, nodes: [seed], edges: [], truncated: false, usage: null, documents: [] };
      }
      const pathNodes: Array<(typeof nodes)[number]> = [targetTagged];
      const pathEdges: Array<(typeof edges)[number]> = [];
      let cursor = targetTagged.id;
      while (cursor !== seedTagged.id) {
        const step = prev.get(cursor);
        if (!step) break;
        pathEdges.push(step.edge);
        cursor = step.from;
        const node = nodeById(cursor);
        if (node) pathNodes.push(node);
      }
      return finish(pathNodes.reverse(), pathEdges.reverse());
    }
    if (mode === 'usage') {
      const rank = store.apiRanks.find((row) => row.api === seedTagged.label);
      const usage = rank ? { calls: rank.calls, scopes: rank.scopes } : null;
      const related = edges.filter((e) => e.source === seedTagged.id || e.target === seedTagged.id);
      const picked = [seedTagged, ...related.map((e) => nodeById(e.source === seedTagged.id ? e.target : e.source)).filter(Boolean) as Array<(typeof nodes)[number]>];
      return finish(picked, related, usage);
    }
    const depthRaw = numParam(ctx.query.depth);
    const depth = Number.isNaN(depthRaw) ? 1 : Math.min(5, Math.max(1, depthRaw));
    const seen = new Set([seedTagged.id]);
    let frontier = [seedTagged.id];
    const pickedEdges: Array<(typeof edges)[number]> = [];
    for (let level = 0; level < depth; level += 1) {
      const frontierSet = new Set(frontier);
      const nextFrontier: string[] = [];
      for (const edge of edges) {
        let reached: string | null = null;
        if (mode === 'impact') {
          if (frontierSet.has(edge.target)) reached = edge.source;
        } else if (frontierSet.has(edge.source)) {
          reached = edge.target;
        } else if (frontierSet.has(edge.target)) {
          reached = edge.source;
        }
        if (!reached) continue;
        if (!pickedEdges.includes(edge)) pickedEdges.push(edge);
        if (!seen.has(reached)) {
          seen.add(reached);
          nextFrontier.push(reached);
        }
      }
      frontier = nextFrontier;
      if (frontier.length === 0) break;
    }
    const pickedNodes = nodes.filter((node) => seen.has(node.id));
    return finish(pickedNodes, pickedEdges);
  },
};
