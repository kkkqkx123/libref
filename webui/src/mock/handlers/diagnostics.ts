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
    // A pasted demo name selects a single-role preview identity before the
    // auth-mode default is consulted: the login page advertises these names
    // unconditionally, and dev mode is only the anonymous/no-key default.
    // Checking the demo name first keeps a demo login (and its replay after
    // a reload) stable even when the URL no longer carries ?auth=enforced.
    const demo = ctx.key
      ? store.previewIdentities.find((entry) => entry.name === ctx.key)
      : undefined;
    if (demo) return demo;
    if (mockAuthMode() === 'dev') return store.devPrincipal;
    if (!ctx.auth || !ctx.key) {
      fail(401, 'unauthorized', 'Authentication is required in enforced mode');
    }
    // Any other key keeps the historical all-powerful enforced principal.
    // The fallback is loud on purpose: a typoed demo name must never look
    // like a passing role test. This file only ships in preview/mock builds.
    console.warn(
      '[preview-auth] unknown demo name, falling back to the all-powerful enforced principal; see docs/dev/preview/roles.md',
    );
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
