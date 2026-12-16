// Mock handlers for health, identity and metrics.
import { faultFor, mockAuthMode } from '../scenario';
import { getStore, requireScope, resolveIdentity } from '../store';
import { fail } from '../paging';
import { MockFailure, type MockRegistry } from '../index';

function authFault(): void {
  const fault = faultFor('auth');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message);
}

export const diagnosticsHandlers: MockRegistry = {
  'GET /health': () => {
    return { ok: true, fingerprint: getStore().fingerprint };
  },

  'GET /readyz': () => {
    const store = getStore();
    if (faultFor('health')) {
      return {
        ok: false,
        checks: { sqlite: 'ok', vector: 'degraded', embed: 'ok', chat: 'disabled' },
        fingerprint: store.fingerprint,
        generation: store.generation,
      };
    }
    return {
      ok: true,
      checks: { sqlite: 'ok', vector: 'ok', embed: 'ok', chat: 'ok' },
      fingerprint: store.fingerprint,
      generation: store.generation,
    };
  },

  'GET /me': (ctx) => {
    authFault();
    const store = getStore();
    // A pasted demo name selects a single-role preview identity before the
    // auth-mode default is consulted: the login page advertises these names
    // unconditionally, and dev mode is only the anonymous/no-key default.
    const identity = resolveIdentity(ctx.key);
    if (!identity) {
      fail(401, 'unauthorized', 'Authentication is required in enforced mode');
    }
    const isDemo = store.previewIdentities.some((entry) => entry.name === ctx.key);
    if (identity === store.enforcedPrincipal && ctx.key && !isDemo && mockAuthMode() === 'enforced') {
      // The fallback is loud on purpose: a typoed demo name must never look
      // like a passing role test. This file only ships in preview/mock builds.
      console.warn(
        '[preview-auth] unknown demo name, falling back to the all-powerful enforced principal; see docs/dev/preview/roles.md',
      );
    }
    return identity;
  },

  'GET /metrics': (ctx) => {
    requireScope(ctx, 'read');
    const store = getStore();
    return {
      uptime_seconds: Math.max(1, Math.floor((Date.now() - store.bootTime) / 1000)),
      duration_ms_p50: 12,
      duration_ms_p95: 48,
      counters: {
        http_requests_total: store.requestCount,
        quota_denials_total: store.quotaDenials,
        jobs_total: store.jobs.length,
        pending_index_requests: store.indexRequests.filter((item) => item.status === 'pending').length,
      },
    };
  },
};
