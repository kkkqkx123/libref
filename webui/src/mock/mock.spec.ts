// Semantic contract checks for the mock backend.
// Every write must be visible to the next read, state machines must reject
// illegal transitions loudly, and failure shapes must match the real client.
import { beforeEach, describe, expect, it } from 'vitest';
import { api, ApiError } from '../api/client.preview';
import { authStore } from '../stores/auth';
import { registeredKeys } from './index';
import { getStore, resetStore } from './store';

beforeEach(() => {
  globalThis.__LIBREF_MOCK_NOWAIT__ = true;
  resetStore();
  localStorage.clear();
});

async function fails(
  task: Promise<unknown>,
  status: number,
  code: string,
): Promise<ApiError> {
  try {
    await task;
  } catch (err) {
    expect(err).toBeInstanceOf(ApiError);
    const failure = err as ApiError;
    expect(failure.status).toBe(status);
    expect(failure.code).toBe(code);
    expect(failure.requestId.length).toBeGreaterThan(0);
    return failure;
  }
  throw new Error('expected the mock call to fail');
}

describe('registry', () => {
  it('covers every endpoint the UI can call', () => {
    expect(registeredKeys().length).toBeGreaterThanOrEqual(50);
  });
});

describe('retrieval and reading', () => {
  it('searches with limit and validation', async () => {
    const { data, requestId } = await api('/search', { params: { query: 'httpx' } });
    expect(requestId.length).toBeGreaterThan(0);
    expect(data.items.length).toBeGreaterThan(0);
    expect(data.answerable).toBe(true);
    const limited = await api('/search', { params: { query: 'httpx', limit: 1 } });
    expect(limited.data.items).toHaveLength(1);
    await fails(api('/search', { params: { query: ' ' } }), 400, 'invalid_argument');
    await fails(api('/search', { params: { query: 'httpx', limit: 101 } }), 400, 'invalid_limit');
  });

  it('lists libraries then versions', async () => {
    const libraries = await api('/catalog', {});
    expect(libraries.data.kind).toBe('libraries');
    expect(libraries.data.items.length).toBe(2);
    const versions = await api('/catalog', { params: { library: 'httpx', ecosystem: 'pypi' } });
    expect(versions.data.kind).toBe('versions');
    expect(versions.data.items.length).toBe(2);
  });

  it('reads known pages and reports missing ones', async () => {
    const page = await api('/read', { params: { url: 'https://www.python-httpx.org/quickstart/' } });
    expect(page.data.library).toBe('httpx');
    expect(page.data.chunk_details?.length).toBe(1);
    await fails(
      api('/read', { params: { url: 'https://example.com/missing' } }),
      404,
      'page_not_found',
    );
    await fails(
      api('/read', { params: { url: 'https://www.python-httpx.org/quickstart/', mode: 'sideways' as never } }),
      400,
      'invalid_argument',
    );
  });

  it('pages the page inventory', async () => {
    const first = await api('/pages', { params: { library: 'httpx', version: '0.28.1', limit: 2, offset: 0 } });
    expect(first.data.total).toBe(3);
    expect(first.data.items).toHaveLength(2);
    const second = await api('/pages', { params: { library: 'httpx', version: '0.28.1', limit: 2, offset: 2 } });
    expect(second.data.items).toHaveLength(1);
    expect(second.data.items[0].id).not.toBe(first.data.items[0].id);
    await fails(api('/pages', { params: { library: 'httpx', version: '0.28.1', limit: 201 } }), 400, 'invalid_limit');
    await fails(api('/pages', { params: { library: '', version: '' } }), 400, 'invalid_argument');
  });

  it('answers with grounded citations', async () => {
    const { data } = await api('/answer', { params: { query: 'how to set a timeout' } });
    expect(data.citations.length).toBe(1);
    expect(data.cited_ids).toEqual(data.citations.map((citation) => citation.id));
  });
});

describe('insights', () => {
  it('serves api ranks and args with limit caps', async () => {
    const usage = await api('/api-insight', { params: { view: 'usage' } });
    expect(usage.data.items.length).toBe(3);
    const args = await api('/api-insight', { params: { view: 'args' } });
    expect(args.data.view).toBe('args');
    await fails(api('/api-insight', { params: { view: 'nope' as never } }), 400, 'invalid_argument');
    await fails(api('/api-insight', { params: { view: 'usage', limit: 501 } }), 400, 'invalid_limit');
  });

  it('pages call rows by offset', async () => {
    const first = await api('/call-insight', { params: { view: 'callee', limit: 1, offset: 0 } });
    const second = await api('/call-insight', { params: { view: 'callee', limit: 1, offset: 1 } });
    expect(first.data.items).toHaveLength(1);
    expect(second.data.items).toHaveLength(1);
    expect(second.data.items[0]).not.toEqual(first.data.items[0]);
  });

  it('covers the remaining insight views', async () => {
    const symbols = await api('/symbol-insight', { params: { view: 'detail' } });
    expect(symbols.data.items.length).toBe(2);
    const signatures = await api('/symbol-insight', { params: { view: 'signature' } });
    expect(signatures.data.items.length).toBe(1);
    const imports = await api('/import-insight', { params: { view: 'imports' } });
    expect(imports.data.items.length).toBe(2);
    const evidence = await api('/pattern-insight', { params: { view: 'evidence' } });
    expect(evidence.data.items.length).toBe(1);
    const doc = await api('/doc-insight', { params: { view: 'links', library: 'httpx', version: '0.28.1' } });
    expect(doc.data.view).toBe('links');
    const health = await api('/mining-health', {});
    expect(health.data.patterns).toBe(2);
    const graph = await api('/graph', { params: { entity: 'httpx.get' } });
    expect(graph.data.nodes?.length).toBe(3);
    await fails(api('/graph', { params: { entity: '' } }), 400, 'invalid_argument');
    await fails(api('/doc-insight', { params: { view: 'nope' as never, library: 'httpx', version: '0.28.1' } }), 400, 'invalid_argument');
  });

  it('resolves libraries and reports link stats', async () => {
    const resolved = await api('/resolve', { params: { name: 'httpx' } });
    expect(resolved.data.version).toBe('0.28.1');
    await fails(api('/resolve', { params: { name: 'no-such-lib' } }), 404, 'not_found');
    await fails(api('/resolve', { params: { name: 'httpx', target: 'sideways' as never } }), 400, 'invalid_argument');
    const pageStats = await api('/link-stats', { params: { library: 'httpx', version: '0.28.1', url: 'https://www.python-httpx.org/quickstart/' } });
    expect(pageStats.data).toMatchObject({ kind: 'page' });
    const versionStats = await api('/link-stats', { params: { library: 'httpx', version: '0.28.1' } });
    expect(versionStats.data).toMatchObject({ edges: 6 });
  });
});

describe('discovery writes', () => {
  it('probes, registers and scrapes into the job list', async () => {
    const probe = await api('/doc-probe', { method: 'POST', body: { start_url: 'https://example.com/docs/', prefilter: false } });
    expect(probe.data.accepted).toBe(4);
    await fails(api('/doc-probe', { method: 'POST', body: { start_url: '', prefilter: false } }), 400, 'invalid_argument');
    const repo = await api('/repo-probe', { method: 'POST', body: { source: 'https://github.com/encode/httpx' } });
    expect(repo.data.effective_files).toBe(2);
    const registered = await api('/doc-source-register', {
      method: 'POST',
      body: { library: 'httpx', version: '0.28.1', start_url: 'https://example.com/docs/', source_role: 'doc_snippet' },
    });
    expect(registered.data.source_id).toBeGreaterThanOrEqual(100);
    await fails(
      api('/doc-source-register', { method: 'POST', body: { library: '', version: '', start_url: '', source_role: 'doc_snippet' } }),
      400,
      'invalid_argument',
    );
    const scraped = await api('/scrape', { method: 'POST', body: { start_url: 'https://example.com/docs/', ecosystem: 'custom' } });
    const jobs = await api('/jobs', {});
    expect(jobs.data.jobs.some((job) => job.id === scraped.data.id && job.status === 'pending')).toBe(true);
  });
});

describe('jobs state machine', () => {
  it('creates, details and cancels jobs', async () => {
    const created = await api('/jobs', {
      method: 'POST',
      body: { kind: 'mine_patterns', params: { library: 'httpx', version: '0.28.1', include_ambiguous: false } },
    });
    const detail = await api('/jobs/{job_id}', { pathParams: { job_id: created.data.id } });
    expect(detail.data.status).toBe('pending');
    await api('/jobs/{job_id}/cancel', { method: 'POST', pathParams: { job_id: created.data.id } });
    const cancelled = await api('/jobs/{job_id}', { pathParams: { job_id: created.data.id } });
    expect(cancelled.data.status).toBe('failed');
    // Cancelling a terminal job stays successful: the operation is idempotent.
    await api('/jobs/{job_id}/cancel', { method: 'POST', pathParams: { job_id: created.data.id } });
    await fails(api('/jobs/{job_id}', { pathParams: { job_id: 9999 } }), 404, 'job_not_found');
    await fails(
      api('/jobs', { method: 'POST', body: { kind: 'mine_patterns', params: null as never } }),
      400,
      'invalid_argument',
    );
  });

  it('moves index requests through approve and reject', async () => {
    const created = await api('/index-requests', {
      method: 'POST',
      body: { kind: 'docs', library: 'httpx', version: '0.29.0', prefilter: false, update: false, fresh: false, include_prerelease: false },
    });
    expect(created.data.status).toBe('pending');
    await fails(
      api('/index-requests', { method: 'POST', body: { kind: 'docs', library: 'httpx', version: '0.29.0', prefilter: false, update: false, fresh: false, include_prerelease: false } }),
      409,
      'index_request_conflict',
    );
    const pending = await api('/index-requests/pending', { params: { limit: 50 } });
    expect(pending.data.items.some((item) => item.id === created.data.id)).toBe(true);
    await api('/index-requests/{request_id}/approve', {
      method: 'POST',
      pathParams: { request_id: created.data.id },
    });
    const approved = await api('/index-requests/{request_id}', {
      pathParams: { request_id: created.data.id },
    });
    expect(approved.data.status).toBe('approved');
    await fails(
      api('/index-requests/{request_id}/approve', { method: 'POST', pathParams: { request_id: created.data.id } }),
      409,
      'index_request_conflict',
    );
    const second = await api('/index-requests', {
      method: 'POST',
      body: { kind: 'repo', library: 'fastapi', version: '0.115.0', prefilter: false, update: false, fresh: false, include_prerelease: false },
    });
    await fails(
      api('/index-requests/{request_id}/reject', { method: 'POST', pathParams: { request_id: second.data.id }, body: { reason: '' } }),
      400,
      'invalid_argument',
    );
    await api('/index-requests/{request_id}/reject', {
      method: 'POST',
      pathParams: { request_id: second.data.id },
      body: { reason: 'out of scope' },
    });
    const rejected = await api('/index-requests/{request_id}', {
      pathParams: { request_id: second.data.id },
    });
    expect(rejected.data.status).toBe('rejected');
    const third = await api('/index-requests', {
      method: 'POST',
      body: { kind: 'docs', library: 'fastapi', version: '0.115.0', prefilter: false, update: false, fresh: false, include_prerelease: false },
    });
    await api('/index-requests/{request_id}/cancel', {
      method: 'POST',
      pathParams: { request_id: third.data.id },
    });
    const cancelled = await api('/index-requests/{request_id}', {
      pathParams: { request_id: third.data.id },
    });
    expect(cancelled.data.status).toBe('cancelled');
    await fails(api('/index-requests/{request_id}', { pathParams: { request_id: 9999 } }), 404, 'not_found');
  });
});

describe('review and feedback', () => {
  it('enforces the review state machine', async () => {
    await api('/review', { method: 'POST', body: { action: 'approve', entity_id: 501, limit: 50 } });
    expect(getStore().review.find((row) => row.entity_id === 501)?.status).toBe('approved');
    await fails(
      api('/review', { method: 'POST', body: { action: 'approve', entity_id: 501, limit: 50 } }),
      409,
      'review_conflict',
    );
    await api('/review', { method: 'POST', body: { action: 'reopen', entity_id: 503, limit: 50 } });
    expect(getStore().review.find((row) => row.entity_id === 503)?.status).toBe('pending');
    await fails(
      api('/review', { method: 'POST', body: { action: 'reopen', entity_id: 501, limit: 50 } }),
      409,
      'review_conflict',
    );
    await fails(
      api('/review', { method: 'POST', body: { action: 'approve', entity_id: 9999, limit: 50 } }),
      404,
      'not_found',
    );
  });

  it('creates and resolves feedback exactly once', async () => {
    await fails(api('/feedback', { method: 'POST', body: { entity_type: 'call_instance', entity_id: 0, kind: 'general', body: '' } }), 400, 'invalid_argument');
    const created = await api('/feedback', {
      method: 'POST',
      body: { entity_type: 'call_instance', entity_id: 501, kind: 'correction', body: 'Wrong receiver.' },
    });
    expect(created.data.ok).toBe(true);
    const listed = await api('/feedback', { params: { limit: 50 } });
    expect(listed.data.items.some((item) => item.id === created.data.id && item.status === 'open')).toBe(true);
    await api('/feedback/{feedback_id}/resolve', {
      method: 'POST',
      pathParams: { feedback_id: created.data.id },
    });
    await fails(
      api('/feedback/{feedback_id}/resolve', { method: 'POST', pathParams: { feedback_id: created.data.id } }),
      409,
      'review_conflict',
    );
    const open = await api('/feedback', { params: { limit: 50, status: 'open' } });
    expect(open.data.items.every((item) => item.status === 'open')).toBe(true);
  });
});

describe('admin', () => {
  it('issues keys once and revokes them', async () => {
    const issued = await api('/admin/keys', {
      method: 'POST',
      body: { name: 'walkthrough', tenant_id: 'default', kind: 'human', roles: [], scopes: ['read'] },
    });
    expect(issued.data.key.startsWith(issued.data.prefix)).toBe(true);
    const keys = await api('/admin/keys', {});
    expect(keys.data.items.some((row) => row.id === issued.data.id)).toBe(true);
    await api('/admin/keys/{key_id}', { method: 'DELETE', pathParams: { key_id: issued.data.id } });
    expect(getStore().keys.find((row) => row.id === issued.data.id)?.revoked_at).not.toBeNull();
    await fails(api('/admin/keys/{key_id}', { method: 'DELETE', pathParams: { key_id: 9999 } }), 404, 'not_found');
  });

  it('manages principals, quotas and config', async () => {
    const principals = await api('/admin/principals', {});
    expect(principals.data.items.length).toBe(2);
    const attached = await api('/admin/principals/{principal_id}/keys', {
      method: 'POST',
      pathParams: { principal_id: 2 },
      body: { scopes: ['read'] },
    });
    expect(attached.data.prefix.length).toBeGreaterThan(0);
    const revoked = await api('/admin/principals/{principal_id}/keys', {
      method: 'DELETE',
      pathParams: { principal_id: 2 },
    });
    expect(revoked.data.revoked).toBeGreaterThanOrEqual(1);
    const quotas = await api('/admin/quota/policies', {});
    expect(quotas.data.items.length).toBe(2);
    await fails(
      api('/admin/quota/policies', { method: 'PUT', body: { resource: '', limit_value: 10 } as never }),
      400,
      'invalid_argument',
    );
    await api('/admin/quota/policies', {
      method: 'PUT',
      body: { tenant_id: 'default', resource: 'http_requests', limit_value: 5000, window_type: 'hour' },
    });
    const before = (await api('/admin/config/refresh', { method: 'POST' })).data;
    expect(before.fingerprint).not.toBe(before.old_fingerprint);
    const health = await api('/health', { auth: false });
    expect(health.data.fingerprint).toBe(before.fingerprint);
  });
});

describe('diagnostics and scenarios', () => {
  it('reports health, readiness and derived metrics', async () => {
    const health = await api('/health', { auth: false });
    expect(health.data.ok).toBe(true);
    const ready = await api('/readyz', { auth: false });
    expect(ready.data.checks?.sqlite).toBe('ok');
    const before = (await api('/metrics', {})).data.counters?.http_requests_total as number;
    await api('/health', { auth: false });
    await api('/health', { auth: false });
    const after = (await api('/metrics', {})).data.counters?.http_requests_total as number;
    expect(after).toBeGreaterThan(before);
  });

  it('serves the dev principal without a key', async () => {
    const { data } = await api('/me', { auth: false });
    expect(data.scopes).toContain('read');
  });

  it('enforces authentication in enforced mode', async () => {
    localStorage.setItem('mockAuth', 'enforced');
    try {
      await fails(api('/me', { auth: false }), 401, 'unauthorized');
      localStorage.setItem('libref.api_key', 'mock-operator-key');
      const { data } = await api('/me', {});
      expect(data.scopes).toContain('read');
    } finally {
      localStorage.removeItem('mockAuth');
      localStorage.removeItem('libref.api_key');
    }
  });

  it('accepts the in-memory key before it is persisted (login sequence)', async () => {
    localStorage.setItem('mockAuth', 'enforced');
    const previous = authStore.key;
    // login() assigns the store first and persists afterwards; the in-flight
    // /me must already carry the fresh key without any storage write.
    authStore.key = 'fresh-login-key';
    try {
      const { data } = await api('/me', {});
      expect(data.scopes).toContain('read');
    } finally {
      authStore.key = previous;
      localStorage.removeItem('mockAuth');
    }
  });

  it('maps pasted demo names to single-role preview identities', async () => {
    localStorage.setItem('mockAuth', 'enforced');
    try {
      localStorage.setItem('libref.api_key', 'demo-developer');
      const developer = await api('/me', {});
      expect(developer.data.name).toBe('demo-developer');
      expect(developer.data.roles).toEqual(['developer']);
      expect(developer.data.scopes).toContain('index:request');
      expect(developer.data.scopes).not.toContain('index:approve');
      expect(developer.data.scopes).not.toContain('review:write');

      localStorage.setItem('libref.api_key', 'demo-kb-admin');
      const kbAdmin = await api('/me', {});
      expect(kbAdmin.data.roles).toEqual(['kb_admin']);
      expect(kbAdmin.data.scopes).toContain('index:approve');
      expect(kbAdmin.data.scopes).toContain('review:write');
      expect(kbAdmin.data.scopes).not.toContain('ingest:write');
      expect(kbAdmin.data.scopes).not.toContain('jobs:write');

      localStorage.setItem('libref.api_key', 'demo-sys-admin');
      const sysAdmin = await api('/me', {});
      expect(sysAdmin.data.roles).toEqual(['sys_admin']);
      expect(sysAdmin.data.scopes).toContain('admin:keys');
      expect(sysAdmin.data.scopes).not.toContain('review:read');
    } finally {
      localStorage.removeItem('mockAuth');
      localStorage.removeItem('libref.api_key');
    }
  });

  it('maps a pasted demo name in default dev mode without enforced opt-in', async () => {
    // Regression: the login page advertises demo names unconditionally, so
    // pasting one must select that identity even when neither ?auth=enforced
    // nor mockAuth=enforced is present (the fresh-visitor path, and the
    // stored-key replay after a reload drops the query string).
    localStorage.removeItem('mockAuth');
    try {
      localStorage.setItem('libref.api_key', 'demo-external');
      const { data } = await api('/me', {});
      expect(data.name).toBe('demo-external');
      expect(data.roles).toEqual(['external']);
      expect(data.scopes).toEqual(['read', 'index:request']);
      expect(data.scopes).not.toContain('index:approve');
      expect(data.scopes).not.toContain('review:read');
      expect(data.scopes).not.toContain('admin:keys');
    } finally {
      localStorage.removeItem('libref.api_key');
    }
  });

  it('keeps the all-powerful principal for non-demo keys', async () => {
    localStorage.setItem('mockAuth', 'enforced');
    try {
      localStorage.setItem('libref.api_key', 'mock-operator-key');
      const { data } = await api('/me', {});
      expect(data.name).toBe('api-operator');
      expect(data.scopes).toContain('index:approve');
      expect(data.scopes).toContain('review:write');
    } finally {
      localStorage.removeItem('mockAuth');
      localStorage.removeItem('libref.api_key');
    }
  });

  it('renders the empty scenario without changing shapes', async () => {
    localStorage.setItem('mockScenario', 'empty');
    try {
      const { data } = await api('/search', { params: { query: 'httpx' } });
      expect(data.items).toEqual([]);
      expect(data.count).toBe(0);
      const catalog = await api('/catalog', {});
      expect(catalog.data.items).toEqual([]);
    } finally {
      localStorage.removeItem('mockScenario');
    }
  });

  it('fails everything in the error scenario', async () => {
    localStorage.setItem('mockScenario', 'error');
    try {
      await fails(api('/health', { auth: false }), 503, 'unavailable');
    } finally {
      localStorage.removeItem('mockScenario');
    }
  });

  it('injects quota faults per domain', async () => {
    localStorage.setItem('mockFaults', 'jobs');
    try {
      const failure = await fails(
        api('/jobs', { method: 'POST', body: { kind: 'mine_patterns', params: { library: 'httpx', include_ambiguous: false } } }),
        429,
        'quota_exceeded',
      );
      expect(failure.resetAt).not.toBeNull();
      // Other domains keep working while jobs are faulted.
      const health = await api('/health', { auth: false });
      expect(health.data.ok).toBe(true);
    } finally {
      localStorage.removeItem('mockFaults');
    }
  });
});
