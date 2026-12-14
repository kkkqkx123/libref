// Mock handlers for discovery: probes, source registration and scrape jobs.
import { faultFor } from '../scenario';
import { getStore } from '../store';
import { fail } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function discoveryFault(): void {
  const fault = faultFor('discovery');
  if (fault) {
    getStore().quotaDenials += fault.status === 429 ? 1 : 0;
    throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
  }
}

function bodyOf(ctx: { body?: unknown }): Record<string, unknown> {
  return (ctx.body ?? {}) as Record<string, unknown>;
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

export const discoveryHandlers: MockRegistry = {
  'POST /doc-probe': (ctx) => {
    discoveryFault();
    const body = bodyOf(ctx);
    const startUrl = textOf(body.start_url).trim();
    if (!startUrl) fail(400, 'invalid_argument', 'start_url must not be empty');
    if (body.scope !== undefined && body.scope !== null && typeof body.scope !== 'object') {
      fail(400, 'invalid_scope', 'scope must be an object');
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
      prefix_groups: [],
      samples: [`${startUrl}quickstart/`],
      sample_details: [],
      errors: [],
    };
  },

  'POST /repo-probe': (ctx) => {
    discoveryFault();
    const body = bodyOf(ctx);
    const source = textOf(body.source).trim();
    if (!source) fail(400, 'invalid_argument', 'source must not be empty');
    return {
      source,
      root_kind: 'package',
      total_candidates: 3,
      effective_files: 2,
      skipped: 1,
      oversized: 0,
      truncated: false,
      source_note: 'mock probe of a small demo tree',
      sizes_known: true,
      subdir: null,
      only_files: null,
      unmatched_only_files: [],
      exclude_patterns: [],
      tree_depth: 3,
      candidate_dirs: [{ path: 'src/httpx', files: 12 }],
      candidate_languages: [{ language: 'python', files: 12 }],
      candidate_files: [{ path: 'src/httpx/__init__.py', language: 'python' }],
      role_candidates: [{ role: 'reference_project', score: 0.9 }],
      doc_refs: [],
      samples: [],
      example_dirs: [],
      suffixes: ['.py'],
    };
  },

  'POST /doc-source-register': (ctx) => {
    discoveryFault();
    const body = bodyOf(ctx);
    const library = textOf(body.library).trim();
    const version = textOf(body.version).trim();
    const startUrl = textOf(body.start_url).trim();
    if (!library || !version || !startUrl) {
      fail(400, 'invalid_argument', 'library, version and start_url are required');
    }
    const store = getStore();
    const id = store.nextIds.source;
    store.nextIds.source += 1;
    return {
      source_id: id,
      source_key: `doc:${library}@${version}`,
      version_id: 11,
      source_url: startUrl,
      commit_sha: '',
    };
  },

  'POST /repo-source-register': (ctx) => {
    discoveryFault();
    const body = bodyOf(ctx);
    const library = textOf(body.library).trim();
    const version = textOf(body.version).trim();
    const source = textOf(body.source).trim();
    if (!library || !version || !source) {
      fail(400, 'invalid_argument', 'library, version and source are required');
    }
    const store = getStore();
    const id = store.nextIds.source;
    store.nextIds.source += 1;
    return {
      source_id: id,
      source_key: `repo:${library}@${version}`,
      version_id: 11,
      source_url: source,
      commit_sha: textOf(body.commit_sha),
    };
  },

  'POST /scrape': (ctx) => {
    discoveryFault();
    const body = bodyOf(ctx);
    const startUrl = textOf(body.start_url).trim();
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
    });
    return { id, ok: true };
  },
};
