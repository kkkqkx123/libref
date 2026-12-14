// Mock handlers for jobs and index requests, including their state machines.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore } from '../store';
import { checkLimit, envelope, fail } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function jobsFault(): void {
  const fault = faultFor('jobs');
  if (fault) {
    getStore().quotaDenials += fault.status === 429 ? 1 : 0;
    throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
  }
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function numOf(value: unknown): number {
  const parsed = typeof value === 'string' || typeof value === 'number' ? Number(value) : NaN;
  return Number.isFinite(parsed) ? Math.floor(parsed) : NaN;
}

function jobSummary(job: { id: number; kind: string; status: string; error: string | null; finished_at: string | null }): {
  id: number; kind: string; status: string; finished_at: string | null; error: string | null;
} {
  return { id: job.id, kind: job.kind, status: job.status, finished_at: job.finished_at, error: job.error };
}

function jobDetail(job: { id: number; kind: string; status: string; error: string | null; finished_at: string | null; params: Record<string, unknown> }): Record<string, unknown> {
  if (job.kind === 'induce_labels') {
    return {
      id: job.id,
      status: job.status,
      error: job.error,
      finished_at: job.finished_at,
      kind: 'induce_labels',
      params: { library: 'httpx', ...job.params },
    };
  }
  if (job.kind === 'scrape_docs' || job.kind === 'index_repo') {
    return {
      id: job.id,
      status: job.status,
      error: job.error,
      finished_at: job.finished_at,
      kind: job.kind,
      params: { library: 'httpx', ...job.params },
    };
  }
  return {
    id: job.id,
    status: job.status,
    error: job.error,
    finished_at: job.finished_at,
    kind: 'mine_patterns',
    params: { library: 'httpx', version: '0.28.1', ...job.params },
  };
}

const AT = '2026-06-01T00:00:00Z';

export const jobsHandlers: MockRegistry = {
  'GET /jobs': (ctx) => {
    jobsFault();
    const store = getStore();
    const onlyId = numOf(ctx.query.job_id);
    const rows = store.jobs.filter((job) => Number.isNaN(onlyId) || job.id === onlyId);
    return { jobs: (scenarioIsEmpty() ? [] : rows).map(jobSummary) };
  },

  'POST /jobs': (ctx) => {
    jobsFault();
    const body = ((ctx.body ?? {}) as { kind?: unknown; params?: unknown });
    const kind = textOf(body.kind);
    if (kind !== 'mine_patterns' && kind !== 'induce_labels') {
      fail(400, 'invalid_argument', 'kind must be mine_patterns or induce_labels');
    }
    if (body.params === undefined || body.params === null || typeof body.params !== 'object') {
      fail(400, 'invalid_argument', 'params must be an object');
    }
    const store = getStore();
    const id = store.nextIds.job;
    store.nextIds.job += 1;
    store.jobs.push({ id, kind, status: 'pending', error: null, finished_at: null, params: body.params as Record<string, unknown> });
    return { id, ok: true };
  },

  'GET /jobs/{job_id}': (ctx) => {
    jobsFault();
    const id = numOf(ctx.path.job_id);
    const job = getStore().jobs.find((entry) => entry.id === id);
    if (!job) fail(404, 'job_not_found', `job not found: ${String(ctx.path.job_id)}`);
    return jobDetail(job);
  },

  'POST /jobs/{job_id}/cancel': (ctx) => {
    jobsFault();
    const id = numOf(ctx.path.job_id);
    const job = getStore().jobs.find((entry) => entry.id === id);
    if (!job) fail(404, 'not_found', `job not found: ${String(ctx.path.job_id)}`);
    if (job.status === 'pending' || job.status === 'running') {
      job.status = 'failed';
      job.error = 'cancelled by operator';
      job.finished_at = AT;
    }
    return { ok: true };
  },

  'GET /index-requests': (ctx) => {
    jobsFault();
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const status = textOf(ctx.query.status);
    const rows = getStore().indexRequests.filter((item) => !status || item.status === status);
    return envelope(scenarioIsEmpty() ? [] : rows.slice(0, limit));
  },

  'GET /index-requests/pending': (ctx) => {
    jobsFault();
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const rows = getStore().indexRequests.filter((item) => item.status === 'pending');
    return envelope(scenarioIsEmpty() ? [] : rows.slice(0, limit));
  },

  'GET /index-requests/{request_id}': (ctx) => {
    jobsFault();
    const id = numOf(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    return item;
  },

  'POST /index-requests': (ctx) => {
    jobsFault();
    const body = ((ctx.body ?? {}) as Record<string, unknown>);
    const kind = textOf(body.kind);
    const library = textOf(body.library).trim();
    if (kind !== 'repo' && kind !== 'docs') fail(400, 'invalid_argument', 'kind must be repo or docs');
    if (!library) fail(400, 'invalid_argument', 'library must not be empty');
    const store = getStore();
    const target = textOf(body.target) || `${library}@${textOf(body.version) || 'latest'}`;
    const dupe = store.indexRequests.find(
      (item) => item.kind === kind && item.target === target && item.status === 'pending',
    );
    if (dupe) fail(409, 'index_request_conflict', `a pending request already covers ${target}`);
    const id = store.nextIds.request;
    store.nextIds.request += 1;
    const extra = (body.params ?? {}) as Record<string, unknown>;
    const item = {
      id,
      tenant_id: 'default',
      principal_id: 1,
      requester: 'mock-operator',
      kind: kind as 'repo' | 'docs',
      target,
      source: textOf(body.source) || (kind === 'repo' ? 'reference_project' : 'doc_snippet'),
      params: {
        kind: kind as 'repo' | 'docs',
        library,
        version: textOf(body.version),
        prefilter: body.prefilter === true,
        update: body.update === true,
        fresh: body.fresh === true,
        include_prerelease: body.include_prerelease === true,
        ...extra,
      },
      status: 'pending' as const,
      dedupe_key: `${kind}:${target}`,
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
    const id = numOf(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (item.status !== 'pending') {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status}, not pending`);
    }
    item.status = 'approved';
    item.approved_by = 1;
    item.updated_at = AT;
    return item;
  },

  'POST /index-requests/{request_id}/reject': (ctx) => {
    jobsFault();
    const id = numOf(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (item.status !== 'pending') {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status}, not pending`);
    }
    const reason = textOf(((ctx.body ?? {}) as Record<string, unknown>).reason).trim();
    if (!reason) fail(400, 'invalid_argument', 'reason must not be empty');
    item.status = 'rejected';
    item.reject_reason = reason;
    item.updated_at = AT;
    return item;
  },

  'POST /index-requests/{request_id}/cancel': (ctx) => {
    jobsFault();
    const id = numOf(ctx.path.request_id);
    const item = getStore().indexRequests.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `index request not found: ${String(ctx.path.request_id)}`);
    if (item.status !== 'pending' && item.status !== 'approved') {
      fail(409, 'index_request_conflict', `request ${item.id} is ${item.status} and cannot be cancelled`);
    }
    item.status = 'cancelled';
    item.updated_at = AT;
    return item;
  },
};
