// Mock handlers for health, identity and metrics.
import { faultFor, mockAuthMode } from '../scenario';
import { getStore } from '../store';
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
    if (mockAuthMode() === 'dev') return store.devPrincipal;
    if (!ctx.auth || !ctx.key) {
      fail(401, 'unauthorized', 'Authentication is required in enforced mode');
    }
    return store.enforcedPrincipal;
  },

  'GET /metrics': () => {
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
