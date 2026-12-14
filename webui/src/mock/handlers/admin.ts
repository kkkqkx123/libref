// Mock handlers for principals, API keys, quota policies and config refresh.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore } from '../store';
import { envelope, fail } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function adminFault(): void {
  const fault = faultFor('admin');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function numOf(value: unknown): number {
  const parsed = typeof value === 'string' || typeof value === 'number' ? Number(value) : NaN;
  return Number.isFinite(parsed) ? Math.floor(parsed) : NaN;
}

const AT = '2026-06-01T00:00:00Z';

export const adminHandlers: MockRegistry = {
  'GET /admin/keys': (ctx) => {
    adminFault();
    const tenant = textOf(ctx.query.tenant_id);
    const rows = getStore().keys.filter(
      (row) => !tenant || String(row.principal_id) === tenant || tenant === 'default',
    );
    return envelope(scenarioIsEmpty() ? [] : rows);
  },

  'POST /admin/keys': (ctx) => {
    adminFault();
    const body = ((ctx.body ?? {}) as Record<string, unknown>);
    const name = textOf(body.name).trim();
    if (!name) fail(400, 'invalid_argument', 'name must not be empty');
    const store = getStore();
    const id = store.nextIds.key;
    store.nextIds.key += 1;
    const prefix = `libref_mock${id}`;
    store.keys.push({
      id,
      principal_id: 1,
      key_prefix: prefix,
      scopes: Array.isArray(body.scopes) ? (body.scopes as string[]) : ['read'],
      expires_at: typeof body.expires_at === 'string' ? body.expires_at : null,
      revoked_at: null,
      last_used_at: null,
      created_at: AT,
    });
    return { id, key: `${prefix}.mock-secret-${id}`, prefix };
  },

  'DELETE /admin/keys/{key_id}': (ctx) => {
    adminFault();
    const id = numOf(ctx.path.key_id);
    const row = getStore().keys.find((entry) => entry.id === id);
    if (!row) fail(404, 'not_found', `unknown key: ${String(ctx.path.key_id)}`);
    row.revoked_at = AT;
    return { ok: true };
  },

  'GET /admin/principals': (ctx) => {
    adminFault();
    const tenant = textOf(ctx.query.tenant_id);
    const rows = getStore().principals.filter((row) => !tenant || row.tenant_id === tenant);
    return envelope(scenarioIsEmpty() ? [] : rows);
  },

  'POST /admin/principals/{principal_id}/keys': (ctx) => {
    adminFault();
    const id = numOf(ctx.path.principal_id);
    const principal = getStore().principals.find((entry) => entry.id === id);
    if (!principal) fail(404, 'not_found', `unknown principal: ${String(ctx.path.principal_id)}`);
    const body = ((ctx.body ?? {}) as Record<string, unknown>);
    const store = getStore();
    const keyId = store.nextIds.key;
    store.nextIds.key += 1;
    const prefix = `libref_mock${keyId}`;
    store.keys.push({
      id: keyId,
      principal_id: principal.id,
      key_prefix: prefix,
      scopes: Array.isArray(body.scopes) ? (body.scopes as string[]) : ['read'],
      expires_at: typeof body.expires_at === 'string' ? body.expires_at : null,
      revoked_at: null,
      last_used_at: null,
      created_at: AT,
    });
    return { id: keyId, key: `${prefix}.mock-secret-${keyId}`, prefix };
  },

  'DELETE /admin/principals/{principal_id}/keys': (ctx) => {
    adminFault();
    const id = numOf(ctx.path.principal_id);
    const principal = getStore().principals.find((entry) => entry.id === id);
    if (!principal) fail(404, 'not_found', `unknown principal: ${String(ctx.path.principal_id)}`);
    let revoked = 0;
    for (const row of getStore().keys) {
      if (row.principal_id === principal.id && !row.revoked_at) {
        row.revoked_at = AT;
        revoked += 1;
      }
    }
    return { ok: true, revoked };
  },

  'GET /admin/quota/policies': () => {
    adminFault();
    return envelope(scenarioIsEmpty() ? [] : getStore().quotas);
  },

  'PUT /admin/quota/policies': (ctx) => {
    adminFault();
    const body = ((ctx.body ?? {}) as Record<string, unknown>);
    if (typeof body.resource !== 'string' || !body.resource) {
      fail(400, 'invalid_argument', 'resource must not be empty');
    }
    const limitValue = numOf(body.limit_value);
    if (Number.isNaN(limitValue) || limitValue < 1) {
      fail(400, 'invalid_argument', 'limit_value must be a positive integer');
    }
    const store = getStore();
    const tenant = textOf(body.tenant_id) || 'default';
    const existing = store.quotas.find(
      (row) => row.tenant_id === tenant && row.resource === body.resource,
    );
    const policy = {
      tenant_id: tenant,
      principal_id: null,
      resource: body.resource as string,
      limit_value: limitValue,
      window_type: 'hour' as const,
      updated_at: AT,
    };
    if (existing) {
      existing.limit_value = limitValue;
      existing.updated_at = AT;
    } else {
      store.quotas.push(policy);
    }
    return { ok: true };
  },

  'POST /admin/config/refresh': () => {
    adminFault();
    const store = getStore();
    const old = store.fingerprint;
    store.fingerprint = `mock-fingerprint-${store.generation + 1}`;
    store.generation += 1;
    return { ok: true, old_fingerprint: old, fingerprint: store.fingerprint };
  },
};
