// Mock handlers for principals, API keys, quota policies and config refresh.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope } from '../store';
import { envelope, fail, listParam, numParam, textParam } from '../paging';
import { roleConflicts, ROLE_OPTIONS } from '../../utils/roles';
import { MockFailure, type MockRegistry } from '../index';
import type { MockContext } from '../index';

const AT = '2026-06-01T00:00:00Z';

function adminFault(): void {
  const fault = faultFor('admin');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

function bodyOf(ctx: MockContext): Record<string, unknown> {
  return (ctx.body ?? {}) as Record<string, unknown>;
}

function scopesForRoles(roles: string[]): string[] {
  const scopes = new Set<string>();
  for (const option of ROLE_OPTIONS) {
    if (roles.includes(option.value)) {
      for (const scope of option.scopes) scopes.add(scope);
    }
  }
  return [...scopes];
}

function issueKey(
  store: ReturnType<typeof getStore>,
  principalId: number,
  scopes: string[],
  expiresAt: string | null,
) {
  const id = store.nextIds.key;
  store.nextIds.key += 1;
  const prefix = `libref_mock${id}`;
  store.keys.push({
    id,
    principal_id: principalId,
    key_prefix: prefix,
    scopes,
    expires_at: expiresAt,
    revoked_at: null,
    last_used_at: null,
    created_at: AT,
  });
  return { id, key: `${prefix}.mock-secret-${id}`, prefix };
}

export const adminHandlers: MockRegistry = {
  'GET /admin/keys': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const tenant = textParam(ctx.query.tenant_id);
    const store = getStore();
    const rows = store.keys.filter((row) => {
      if (!tenant) return true;
      const principal = store.principals.find((item) => item.id === row.principal_id);
      return principal ? principal.tenant_id === tenant : tenant === 'default';
    });
    return envelope(scenarioIsEmpty() ? [] : rows);
  },

  'POST /admin/keys': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const body = bodyOf(ctx);
    const name = textParam(body.name).trim();
    if (!name) fail(400, 'invalid_argument', 'name must not be empty');
    const roles = listParam(body.roles);
    const conflicts = roleConflicts(roles);
    if (conflicts.length > 0) {
      fail(400, 'invalid_argument', `conflicting roles: ${conflicts.flat().join(', ')}`);
    }
    const store = getStore();
    const scopes = listParam(body.scopes);
    const principalId = store.nextIds.principal;
    store.nextIds.principal += 1;
    store.principals.push({
      id: principalId,
      tenant_id: textParam(body.tenant_id) || 'default',
      kind: textParam(body.kind) || 'human',
      name,
      status: 'active',
      roles,
      scopes: scopes.length > 0 ? scopes : scopesForRoles(roles),
      conflicting: conflicts,
    });
    const expiresAt = typeof body.expires_at === 'string' ? body.expires_at : null;
    return issueKey(store, principalId, scopes.length > 0 ? scopes : scopesForRoles(roles), expiresAt);
  },

  'DELETE /admin/keys/{key_id}': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const id = numParam(ctx.path.key_id);
    const row = getStore().keys.find((entry) => entry.id === id);
    if (!row) fail(404, 'not_found', `unknown key: ${String(ctx.path.key_id)}`);
    row.revoked_at = AT;
    return { ok: true };
  },

  'GET /admin/principals': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const tenant = textParam(ctx.query.tenant_id);
    const rows = getStore().principals.filter((row) => !tenant || row.tenant_id === tenant);
    return envelope(scenarioIsEmpty() ? [] : rows);
  },

  'POST /admin/principals/{principal_id}/keys': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const id = numParam(ctx.path.principal_id);
    const principal = getStore().principals.find((entry) => entry.id === id);
    if (!principal) fail(404, 'not_found', `unknown principal: ${String(ctx.path.principal_id)}`);
    const body = bodyOf(ctx);
    const store = getStore();
    const scopes = listParam(body.scopes);
    const effective = scopes.length > 0 ? scopes : scopesForRoles(principal.roles);
    const expiresAt = typeof body.expires_at === 'string' ? body.expires_at : null;
    return issueKey(store, principal.id, effective, expiresAt);
  },

  'DELETE /admin/principals/{principal_id}/keys': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:keys');
    const id = numParam(ctx.path.principal_id);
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

  'GET /admin/quota/policies': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:config');
    return envelope(scenarioIsEmpty() ? [] : getStore().quotas);
  },

  'PUT /admin/quota/policies': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:config');
    const body = bodyOf(ctx);
    const resource = textParam(body.resource);
    if (!resource) {
      fail(400, 'invalid_argument', 'resource must not be empty');
    }
    const limitValue = numParam(body.limit_value);
    if (Number.isNaN(limitValue) || limitValue < 0) {
      fail(400, 'invalid_argument', 'limit_value must be a non-negative integer');
    }
    const windowType = textParam(body.window_type) || 'hour';
    if (windowType !== 'hour' && windowType !== 'day' && windowType !== 'month') {
      fail(400, 'invalid_argument', `unknown quota window: ${windowType}`);
    }
    const store = getStore();
    const tenant = textParam(body.tenant_id) || 'default';
    const principalId =
      body.principal_id === null || body.principal_id === undefined
        ? null
        : numParam(body.principal_id);
    if (principalId !== null && Number.isNaN(principalId)) {
      fail(400, 'invalid_argument', 'principal_id must be an integer');
    }
    if (principalId !== null && !store.principals.some((item) => item.id === principalId)) {
      fail(404, 'not_found', `unknown principal: ${principalId}`);
    }
    const existing = store.quotas.find(
      (row) =>
        row.tenant_id === tenant &&
        row.principal_id === principalId &&
        row.resource === resource &&
        row.window_type === windowType,
    );
    if (existing) {
      existing.limit_value = limitValue;
      existing.updated_at = AT;
    } else {
      store.quotas.push({
        tenant_id: tenant,
        principal_id: principalId,
        resource,
        limit_value: limitValue,
        window_type: windowType as 'hour' | 'day' | 'month',
        updated_at: AT,
      });
    }
    return { ok: true };
  },

  'POST /admin/config/refresh': (ctx) => {
    adminFault();
    requireScope(ctx, 'admin:config');
    const store = getStore();
    const old = store.fingerprint;
    store.fingerprint = `mock-fingerprint-${store.generation + 1}`;
    store.generation += 1;
    return { ok: true, old_fingerprint: old, fingerprint: store.fingerprint };
  },
};
