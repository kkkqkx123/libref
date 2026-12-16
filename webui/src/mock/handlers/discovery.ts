// Mock handlers for discovery: probes, source registration and scrape jobs.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope } from '../store';
import { fail, textParam } from '../paging';
import { MockFailure, type MockRegistry } from '../index';
import type { MockContext } from '../index';

const AT = '2026-06-01T00:00:00Z';

function discoveryFault(): void {
  const fault = faultFor('discovery');
  if (fault) {
    getStore().quotaDenials += fault.status === 429 ? 1 : 0;
    throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
  }
}

function bodyOf(ctx: MockContext): Record<string, unknown> {
  return (ctx.body ?? {}) as Record<string, unknown>;
}

function recountVersions(store: ReturnType<typeof getStore>, library: string, ecosystem: string): void {
  const row = store.libraries.find((item) => item.name === library && item.ecosystem === ecosystem);
  if (row) row.versions = (store.versions[`${ecosystem}/${library}`] || []).length;
}

/**
 * Resolve the version row a registration belongs to, creating library and
 * version rows in the mock catalogue when the pair is new so the follow-up
 * catalogue reads see the registered source.
 */
function ensureVersionRow(
  ctx: MockContext,
  kind: 'docs' | 'repo',
  body: Record<string, unknown>,
): { versionId: number; ecosystem: string } {
  const store = getStore();
  const library = textParam(body.library);
  const version = textParam(body.version);
  const knownLibrary = store.libraries.find((item) => item.name === library);
  const ecosystem = textParam(body.ecosystem) || knownLibrary?.ecosystem || 'custom';
  const key = `${ecosystem}/${library}`;
  store.versions[key] = store.versions[key] || [];
  let versionRow = store.versions[key].find((row) => row.version === version);
  if (!versionRow) {
    versionRow = {
      id: store.nextIds.version,
      version,
      registry_confirmed: false,
      prerelease: /a\d|b\d|rc\d|dev|alpha|beta/.test(version),
      created_at: AT,
      ecosystem,
      pages: 0,
    };
    store.nextIds.version += 1;
    store.versions[key].push(versionRow);
  }
  let libraryRow = store.libraries.find(
    (item) => item.name === library && item.ecosystem === ecosystem,
  );
  if (!libraryRow) {
    libraryRow = {
      id: store.nextIds.library,
      ecosystem,
      name: library,
      description: null,
      homepage: null,
      docs_url: kind === 'docs' ? textParam(body.start_url) || null : null,
      repo_url: kind === 'repo' ? textParam(body.source) || null : null,
      resolved_from: 'explicit',
      resolved_at: AT,
      versions: 0,
    };
    store.nextIds.library += 1;
    store.libraries.push(libraryRow);
  }
  recountVersions(store, library, ecosystem);
  void ctx;
  return { versionId: versionRow.id, ecosystem };
}

export const discoveryHandlers: MockRegistry = {
  'POST /doc-probe': (ctx) => {
    discoveryFault();
    requireScope(ctx, 'read');
    const body = bodyOf(ctx);
    const startUrl = textParam(body.start_url).trim();
    if (!startUrl) fail(400, 'invalid_argument', 'start_url must not be empty');
    if (body.scope !== undefined && body.scope !== null && typeof body.scope !== 'object') {
      fail(400, 'invalid_argument', 'scope must be an object');
    }
    if (scenarioIsEmpty()) {
      return {
        start_url: startUrl,
        source: 'doc_snippet',
        total_discovered: 0,
        accepted: 0,
        rejected: 0,
        truncated: false,
        failed: false,
        cross_site: 0,
        max_pages: null,
        budget_exceeded: false,
        follow_links: true,
        follow_expansion_unknown: false,
        prefix_groups: [],
        samples: [],
        sample_details: [],
        errors: {},
        code_stats: [],
        language_distribution: {},
        usage_marked_pages: [],
        code_budget_hint: '',
      };
    }
    let sampleUrl = `${startUrl}quickstart/`;
    try {
      sampleUrl = new URL('quickstart/', startUrl).toString();
    } catch {
      // Keep the naive join for non-URL inputs.
    }
    return {
      start_url: startUrl,
      source: 'doc_snippet',
      total_discovered: 6,
      accepted: 4,
      rejected: 2,
      truncated: false,
      failed: false,
      cross_site: 0,
      max_pages: null,
      budget_exceeded: false,
      follow_links: true,
      follow_expansion_unknown: false,
      prefix_groups: [{ prefix: '/docs/', count: 4 }],
      samples: [sampleUrl],
      sample_details: [
        {
          url: sampleUrl,
          status: 200,
          content_type: 'text/html',
          title: 'Quickstart',
          error: '',
          outlink_total: 6,
          outlink_external: 1,
          external_domains: [],
          head_truncated: false,
        },
      ],
      errors: {},
      code_stats: [
        {
          url: sampleUrl,
          blocks: 3,
          languages: { python: 2 },
          parsable: true,
          usage_marked: true,
          over_budget: false,
        },
      ],
      language_distribution: { python: 2 },
      usage_marked_pages: [sampleUrl],
      code_budget_hint: '',
    };
  },

  'POST /repo-probe': (ctx) => {
    discoveryFault();
    requireScope(ctx, 'read');
    const body = bodyOf(ctx);
    const source = textParam(body.source).trim();
    if (!source) fail(400, 'invalid_argument', 'source must not be empty');
    const maxFiles = typeof body.max_files === 'number' ? body.max_files : NaN;
    const truncated = Number.isFinite(maxFiles) && maxFiles < 3;
    if (scenarioIsEmpty()) {
      return {
        source,
        root_kind: 'package',
        total_candidates: 0,
        effective_files: 0,
        skipped: 0,
        oversized: 0,
        truncated: false,
        source_note: 'mock probe of an empty tree',
        sizes_known: true,
        subdir: null,
        only_files: null,
        unmatched_only_files: [],
        exclude_patterns: [],
        tree_depth: 3,
        candidate_dirs: [],
        candidate_languages: [],
        candidate_files: [],
        role_candidates: [],
        doc_references: [],
        samples: [],
        example_candidate_dirs: [],
        suffixes: [],
        suffix_groups: [],
        top_dirs: [],
        manifest_deps: [],
      };
    }
    return {
      source,
      root_kind: 'package',
      total_candidates: 3,
      effective_files: 2,
      skipped: 1,
      oversized: 0,
      truncated,
      source_note: 'mock probe of a small demo tree',
      sizes_known: true,
      subdir: null,
      only_files: null,
      unmatched_only_files: [],
      exclude_patterns: [],
      tree_depth: 3,
      candidate_dirs: [{ directory: 'src/httpx', files: 12 }],
      candidate_languages: [{ language: 'python', files: 12 }],
      candidate_files: [{ path: 'src/httpx/__init__.py', language: 'python' }],
      role_candidates: [{ file: 'src/httpx/__init__.py', role: 'reference_project' }],
      doc_references: [{ doc: 'README.md', refs: 1 }],
      samples: [],
      example_candidate_dirs: [{ directory: 'examples', files: 2 }],
      suffixes: ['.py'],
      suffix_groups: [{ suffix: '.py', count: 12 }],
      top_dirs: [{ directory: 'src', files: 12 }],
      manifest_deps: [{ ecosystem: 'pypi', name: 'httpx', req: '>=0.28' }],
    };
  },

  'POST /doc-source-register': (ctx) => {
    discoveryFault();
    requireScope(ctx, 'ingest:write');
    const body = bodyOf(ctx);
    const library = textParam(body.library).trim();
    const version = textParam(body.version).trim();
    const startUrl = textParam(body.start_url).trim();
    if (!library || !version || !startUrl) {
      fail(400, 'invalid_argument', 'library, version and start_url are required');
    }
    const store = getStore();
    const { versionId, ecosystem } = ensureVersionRow(ctx, 'docs', body);
    const id = store.nextIds.source;
    store.nextIds.source += 1;
    const record = {
      source_id: id,
      source_key: `doc:${library}@${version}`,
      version_id: versionId,
      source_url: startUrl,
      commit_sha: '',
      library,
      version,
      ecosystem,
      kind: 'docs' as const,
    };
    store.sources.push(record);
    return {
      source_id: record.source_id,
      source_key: record.source_key,
      version_id: record.version_id,
      source_url: record.source_url,
      commit_sha: record.commit_sha,
    };
  },

  'POST /repo-source-register': (ctx) => {
    discoveryFault();
    requireScope(ctx, 'ingest:write');
    const body = bodyOf(ctx);
    const library = textParam(body.library).trim();
    const version = textParam(body.version).trim();
    const source = textParam(body.source).trim();
    if (!library || !version || !source) {
      fail(400, 'invalid_argument', 'library, version and source are required');
    }
    const store = getStore();
    const { versionId, ecosystem } = ensureVersionRow(ctx, 'repo', body);
    const id = store.nextIds.source;
    store.nextIds.source += 1;
    const record = {
      source_id: id,
      source_key: `repo:${library}@${version}`,
      version_id: versionId,
      source_url: source,
      commit_sha: textParam(body.commit_sha),
      library,
      version,
      ecosystem,
      kind: 'repo' as const,
    };
    store.sources.push(record);
    return {
      source_id: record.source_id,
      source_key: record.source_key,
      version_id: record.version_id,
      source_url: record.source_url,
      commit_sha: record.commit_sha,
    };
  },

  'POST /scrape': (ctx) => {
    discoveryFault();
    requireScope(ctx, 'ingest:write');
    const body = bodyOf(ctx);
    const startUrl = textParam(body.start_url).trim();
    if (!startUrl) fail(400, 'invalid_argument', 'start_url must not be empty');
    const store = getStore();
    const id = store.nextIds.job;
    store.nextIds.job += 1;
    store.jobs.push({
      id,
      kind: 'scrape_docs',
      status: 'pending',
      error: null,
      finished_at: null,
      params: { ...(body as Record<string, unknown>), start_url: startUrl },
      polls: 0,
    });
    return { id, ok: true };
  },
};
