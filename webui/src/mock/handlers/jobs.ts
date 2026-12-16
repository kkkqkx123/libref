// Mock handlers for jobs and index requests, including their state machines.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope } from '../store';
import {
  checkLimit,
  envelope,
  fail,
  listParam,
  numParam,
  textParam,
  truthy,
} from '../paging';
import { dedupeKey, type MutableJob } from '../fixtures';
import { MockFailure, type MockRegistry } from '../index';
import type { MockContext } from '../index';

const AT = '2026-06-01T00:00:00Z';
const INDEX_JOB_KINDS = new Set(['scrape_docs', 'index_repo']);
const ACTIVE_REQUEST_STATUSES = new Set(['pending', 'approved', 'queued', 'running']);

function jobsFault(): void {
  const fault = faultFor('jobs');
  if (fault) {
    getStore().quotaDenials += fault.status === 429 ? 1 : 0;
    throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
  }
}

function bodyOf(ctx: MockContext): Record<string, unknown> {
  return (ctx.body ?? {}) as Record<string, unknown>;
}

function defaultResult(job: MutableJob): unknown {
  switch (job.kind) {
    case 'mine_patterns':
      return { patterns: 3, total_support: 29 };
    case 'induce_labels':
      return { labels: 2 };
    case 'scrape_docs':
      return { pages: 3, chunks: 14 };
    case 'index_repo':
      return { files: 12, calls: 42 };
  }
}

/**
 * Jobs move on their own in the real system; the mock advances a pending or
 * running job by one poll stage per read so list/detail polling terminates.
 */
function advanceJob(job: MutableJob): void {
  if (job.status !== 'pending' && job.status !== 'running') return;
  job.polls = (job.polls || 0) + 1;
  if (job.polls < 2) return;
  job.polls = 0;
  if (job.status === 'pending') {
    job.status = 'running';
  } else {
    job.status = 'done';
    job.error = null;
    job.finished_at = AT;
    if (job.result === undefined) job.result = defaultResult(job);
  }
}

function jobSummary(job: MutableJob) {
  return { id: job.id, kind: job.kind, status: job.status, finished_at: job.finished_at, error: job.error };
}

function jobDetail(job: MutableJob) {
  return {
    id: job.id,
    status: job.status,
    error: job.error,
    finished_at: job.finished_at,
    kind: job.kind,
    params: job.params,
    result: job.result,
  };
}

/** Keep an index request's status in step with its linked job. */
function syncRequest(item: ReturnType<typeof getStore>['indexRequests'][number]): void {
  if (item.job_id === null || item.job_id === undefined) return;
  const job = getStore().jobs.find((entry) => entry.id === item.job_id);
  if (!job) return;
  advanceJob(job);
  if (job.status === 'done' && ['approved', 'queued', 'running'].includes(item.status)) {
    item.status = 'done';
    item.error = '';
    item.updated_at = AT;
  } else if (job.status === 'failed' && ['approved', 'queued', 'running'].includes(item.status)) {
    item.status = 'failed';
    item.error = job.error || 'job failed';
    item.updated_at = AT;
  } else if (job.status === 'running' && item.status === 'queued') {
    item.status = 'running';
    item.updated_at = AT;
  }
}

function stableStringify(value: unknown): string {
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? 'null';
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`;
  const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b));
  return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${stableStringify(v)}`).join(',')}}`;
}

function createIndexJob(item: ReturnType<typeof getStore>['indexRequests'][number]): number {
  const store = getStore();
  const id = store.nextIds.job;
  store.nextIds.job += 1;
  store.jobs.push({
    id,
    kind: item.kind === 'docs' ? 'scrape_docs' : 'index_repo',
    status: 'pending',
    error: null,
    finished_at: null,
    params: { ...item.params, index_request_id: item.id },
    polls: 0,
  });
  return id;
}

function libraryRow(name: string, ecosystem: string | undefined) {
  return getStore().libraries.find(
    (row) => row.name.toLowerCase() === name.toLowerCase() && (!ecosystem || row.ecosystem === ecosystem),
  );
}

function versionRow(library: string, version: string, ecosystem: string | undefined) {
  const store = getStore();
  for (const [key, rows] of Object.entries(store.versions)) {
    const slash = key.indexOf('/');
    if (key.slice(slash + 1) !== library) continue;
    if (ecosystem && key.slice(0, slash) !== ecosystem) continue;
    const row = rows.find((item) => item.version === version);
    if (row) return row;
  }
  return undefined;
}

/** Build the normalized params the backend intake stores for a new request. */
function buildRequestParams(body: Record<string, unknown>, kind: 'docs' | 'repo') {
  const nested = (body.params ?? {}) as Record<string, unknown>;
  const src: Record<string, unknown> = { ...nested, ...body };
  delete src.params;
  const library = textParam(src.library).trim();
  const known = libraryRow(library, textParam(src.ecosystem) || undefined);
  const ecosystem = textParam(src.ecosystem) || known?.ecosystem || 'custom';
  const requestedVersion = textParam(src.version);
  const resolvedVersion =
    requestedVersion ||
    (known
      ? (getStore().versions[`${known.ecosystem}/${known.name}`] || []).find((row) => !row.prerelease)?.version || ''
      : '');
  const address =
    kind === 'repo'
      ? textParam(src.source) || textParam(src.start_url) || known?.repo_url || ''
      : textParam(src.start_url) || known?.docs_url || '';
  const confirmed = versionRow(library, resolvedVersion, ecosystem)?.registry_confirmed;
  const base = {
    kind,
    library,
    version: resolvedVersion,
    ecosystem,
    prefilter: src.prefilter === true,
    update: src.update === true,
    fresh: src.fresh === true,
    include_prerelease: truthy(src.include_prerelease),
    resolved_from: known ? known.resolved_from || 'explicit' : 'explicit',
    registry_confirmed: confirmed ?? true,
  };
  if (kind === 'repo') {
    return {
      address,
      params: {
        ...base,
        source: address,
        subdir: typeof src.subdir === 'string' ? src.subdir : null,
        only_files: listParam(src.only_files).length > 0 ? listParam(src.only_files) : null,
        exclude_patterns:
          listParam(src.exclude_patterns).length > 0 ? listParam(src.exclude_patterns) : null,
        max_files: typeof src.max_files === 'number' ? src.max_files : null,
        source_role: textParam(src.source_role) || null,
        target_filter: (src.target_filter as Record<string, unknown>) || null,
      },
    };
  }
  return {
    address,
    params: {
      ...base,
      start_url: address,
      max_pages: typeof src.max_pages === 'number' ? src.max_pages : null,
      scope: (src.scope as Record<string, unknown>) || {},
    },
  };
}

export const jobsHandlers: MockRegistry = {
  'GET /jobs': (ctx) => {
    jobsFault();
    requireScope(ctx, 'read');
    const store = getStore();
    const limit = checkLimit(ctx.query.limit, 1, 200, 20);
    const onlyId = numParam(ctx.query.job_id);
    for (const job of store.jobs) advanceJob(job);
    const rows = store.jobs.filter((job) => Number.isNaN(onlyId) || job.id === onlyId);
    return { jobs: (scenarioIsEmpty() ? [] : rows.slice(0, limit)).map(jobSummary) };
  },

  'POST /jobs': (ctx) => {
    jobsFault();
    requireScope(ctx, 'jobs:write');
    const body = bodyOf(ctx);
    const kind = textParam(body.kind);
    if (kind !== 'mine_patterns' && kind !== 'induce_labels') {
      fail(400, 'invalid_argument', 'kind must be mine_patterns or induce_labels');
    }
    if (body.params === undefined || body.params === null || typeof body.params !== 'object') {
      fail(400, 'invalid_argument', 'params must be an object');
    }
    const store = getStore();
    const id = store.nextIds.job;
    store.nextIds.job += 1;
    store.jobs.push({ id, kind, status: 'pending', error: null, finished_at: null, params: body.params as Record<string, unknown>, polls: 0 });
    return { id, ok: true };
  },

  'GET /jobs/{job_id}': (ctx) => {
    jobsFault();
    requireScope(ctx, 'read');
    const id = numParam(ctx.path.job_id);
    const job = getStore().jobs.find((entry) => entry.id === id);
    if (!job) fail(404, 'job_not_found', `job not found: ${String(ctx.path.job_id)}`);
    const linked = getStore().indexRequests.filter((item) => item.job_id === job.id);
    if (linked.length > 0) {
      for (const item of linked) syncRequest(item);
    } else {
      advanceJob(job);
    }
    return jobDetail(job);
  },

  'POST /jobs/{job_id}/cancel': (ctx) => {
    jobsFault();
    requireScope(ctx, 'jobs:write');
    const id = numParam(ctx.path.job_id);
    const job = getStore().jobs.find((entry) => entry.id === id);
    if (!job) fail(404, 'not_found', `job not found: ${String(ctx.path.job_id)}`);
    if (INDEX_JOB_KINDS.has(job.kind)) {
      fail(400, 'invalid_argument', 'indexing jobs must be cancelled through index requests');
    }
    if (job.status === 'pending' || job.status === 'running') {
      job.status = 'failed';
      job.error = 'cancelled by operator';
      job.finished_at = AT;
    }
    return { ok: true };
  },

  'GET /index-requests': (ctx) => {
    jobsFault();
    requireScope(ctx, 'index:request');
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const status = textParam(ctx.query.status);
    const store = getStore();
    for (const item of store.indexRequests) syncRequest(item);
    const rows = store.indexRequests.filter((item) => !status || item.status === status);
    return envelope(scenarioIsEmpty() ? [] : rows.slice(0, limit));
  },

  'GET /index-requests/pending': (ctx) => {
    jobsFault();
    requireScope(ctx, 'index:approve');
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const store = getStore();
    for (const item of store.indexRequests) syncRequest(item);
    const rows = store.indexRequests.filter((item) => item.status === 'pending');
    return envelope(scenarioIsEmpty() ? [] : rows.slice(0, limit));
  },

  'GET /index-requests/{request_id}': (ctx) => {
    jobsFault();
    requireScope(ctx, 'read');
    const id = numParam(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    syncRequest(item);
    return item;
  },

  'POST /index-requests': (ctx) => {
    jobsFault();
    const identity = requireScope(ctx, 'index:request');
    const body = bodyOf(ctx);
    const kind = textParam(body.kind);
    const library = textParam(body.library).trim();
    if (kind !== 'repo' && kind !== 'docs') fail(400, 'invalid_argument', 'kind must be repo or docs');
    if (!library) fail(400, 'invalid_argument', 'library must not be empty');
    const { address, params } = buildRequestParams(body, kind as 'docs' | 'repo');
    if (kind === 'docs' && textParam(body.start_url) && !params.version) {
      fail(400, 'invalid_argument', 'version is required for documentation requests');
    }
    if (!address) {
      fail(400, 'invalid_argument', kind === 'repo' ? 'source must not be empty' : 'no documentation address available');
    }
    const target = `${kind}|${params.ecosystem}|${params.library}|${params.version}|${address}`;
    const dedupe = dedupeKey(stableStringify({ kind, target, params }));
    const store = getStore();
    const dupe = store.indexRequests.find(
      (item) => item.dedupe_key === dedupe && ACTIVE_REQUEST_STATUSES.has(item.status),
    );
    if (dupe) fail(409, 'index_request_conflict', `a pending request already covers ${target}`);
    const id = store.nextIds.request;
    store.nextIds.request += 1;
    const item = {
      id,
      tenant_id: identity.tenant_id || 'default',
      principal_id: identity.id,
      requester: identity.name,
      kind: kind as 'repo' | 'docs',
      target,
      source: address,
      params,
      status: 'pending' as const,
      dedupe_key: dedupe,
      approved_by: null,
      reject_reason: '',
      job_id: null,
      error: '',
      created_at: AT,
      updated_at: AT,
    };
    store.indexRequests.push(item);
    return item;
  },

  'POST /index-requests/{request_id}/approve': (ctx) => {
    jobsFault();
    const identity = requireScope(ctx, 'index:approve');
    const id = numParam(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (item.status !== 'pending') {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status}, not pending`);
    }
    if (item.principal_id === identity.id && !identity.scopes.includes('ingest:write')) {
      fail(403, 'forbidden', 'cannot approve own request');
    }
    item.approved_by = identity.id;
    item.job_id = createIndexJob(item);
    item.status = 'queued';
    item.updated_at = AT;
    return item;
  },

  'POST /index-requests/{request_id}/reject': (ctx) => {
    jobsFault();
    const identity = requireScope(ctx, 'index:approve');
    const id = numParam(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (item.status !== 'pending') {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status}, not pending`);
    }
    if (item.principal_id === identity.id && !identity.scopes.includes('ingest:write')) {
      fail(403, 'forbidden', 'cannot reject own request');
    }
    const reason = textParam(bodyOf(ctx).reason).trim();
    if (!reason) fail(400, 'invalid_argument', 'reason must not be empty');
    item.status = 'rejected';
    item.reject_reason = reason;
    item.updated_at = AT;
    return item;
  },

  'POST /index-requests/{request_id}/cancel': (ctx) => {
    jobsFault();
    requireScope(ctx, 'index:request');
    const id = numParam(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (!['pending', 'approved', 'queued'].includes(item.status)) {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status} and cannot be cancelled`);
    }
    if (item.job_id !== null && item.job_id !== undefined) {
      const job = getStore().jobs.find((entry) => entry.id === item.job_id);
      if (job && (job.status === 'pending' || job.status === 'running')) {
        job.status = 'failed';
        job.error = 'cancelled by operator';
        job.finished_at = AT;
      }
    }
    item.status = 'cancelled';
    item.updated_at = AT;
    return item;
  },
};
