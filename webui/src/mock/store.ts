// The single mutable dataset backing the mock API.
// Handlers and the semantic spec share this module, so writes are visible to
// the next read. Reloading the page reseeds everything.
import { createSeed, type Seed } from './fixtures';
import { mockAuthMode } from './scenario';
import { fail } from './paging';
import type { components } from '../api/schema';

type PrincipalResponse = components['schemas']['PrincipalResponse'];

export type MockStore = Seed & {
  requestCount: number;
  quotaDenials: number;
  bootTime: number;
  generation: number;
};

function instantiate(): MockStore {
  return { ...createSeed(), requestCount: 0, quotaDenials: 0, bootTime: Date.now(), generation: 1 };
}

let current: MockStore = instantiate();

export function getStore(): MockStore {
  return current;
}

export function resetStore(): MockStore {
  current = instantiate();
  return current;
}

/**
 * Resolve the caller identity the same way the identity endpoint does:
 * a pasted demo name wins, dev mode falls back to the all-powerful dev
 * identity, enforced mode requires some key and falls back to the
 * historical all-powerful principal. Returns null only for an anonymous
 * caller in enforced mode.
 */
export function resolveIdentity(key: string): PrincipalResponse | null {
  const store = getStore();
  const demo = key ? store.previewIdentities.find((entry) => entry.name === key) : undefined;
  if (demo) return demo;
  if (mockAuthMode() === 'dev') return store.devPrincipal;
  if (!key) return null;
  return store.enforcedPrincipal;
}

export interface IdentityContext {
  key: string;
  auth: boolean;
}

/** Require a scope the way the backend guards do, with the same error codes. */
export function requireScope(ctx: IdentityContext, scope: string): PrincipalResponse {
  const identity = resolveIdentity(ctx.key);
  if (!identity) {
    fail(401, 'unauthorized', 'Authentication is required in enforced mode');
  }
  if (!identity.scopes.includes(scope)) {
    fail(403, 'missing_scope', `missing scope: ${scope}`);
  }
  return identity;
}
