// Mock scenario switches, read from URL query params or localStorage.
// Mirrors the linkrs preview convention: a global scenario plus per-domain
// fault injection and a latency override. Only the mock layer reads these.

export type Scenario = 'normal' | 'slow' | 'error' | 'empty';

export type FaultDomain =
  | 'catalog'
  | 'insight'
  | 'discovery'
  | 'jobs'
  | 'review'
  | 'admin'
  | 'auth'
  | 'health';

export interface DomainFault {
  status: number;
  code: string;
  message: string;
  resetAt?: string;
}

const QUERY_KEYS: Record<string, string> = {
  scenario: 'scenario',
  fail: 'fail',
  latency: 'latency',
  auth: 'auth',
};

const STORAGE_KEYS: Record<string, string> = {
  scenario: 'mockScenario',
  fail: 'mockFaults',
  latency: 'mockLatencyMs',
  auth: 'mockAuth',
};

declare global {
  // Managed by the semantic spec to keep the suite fast.
  // eslint-disable-next-line no-var
  var __LIBREF_MOCK_NOWAIT__: boolean | undefined;
}

function readParam(name: keyof typeof QUERY_KEYS): string | null {
  try {
    const fromQuery = new URLSearchParams(window.location.search).get(
      QUERY_KEYS[name],
    );
    if (fromQuery) return fromQuery;
  } catch {
    // No usable location (SSR or blocked access): fall through to storage.
  }
  try {
    return localStorage.getItem(STORAGE_KEYS[name]);
  } catch {
    return null;
  }
}

export function currentScenario(): Scenario {
  const value = readParam('scenario');
  if (value === 'slow' || value === 'error' || value === 'empty') return value;
  return 'normal';
}

export function scenarioWantsError(): boolean {
  return currentScenario() === 'error';
}

export function scenarioIsEmpty(): boolean {
  return currentScenario() === 'empty';
}

export function mockAuthMode(): 'dev' | 'enforced' {
  return readParam('auth') === 'enforced' ? 'enforced' : 'dev';
}

export function faultFor(domain: FaultDomain): DomainFault | null {
  const configured = readParam('fail');
  if (!configured) return null;
  const domains = configured
    .split(',')
    .map((entry) => entry.trim().toLowerCase())
    .filter(Boolean);
  if (!domains.includes(domain)) return null;
  if (domain === 'jobs' || domain === 'discovery') {
    return {
      status: 429,
      code: 'quota_exceeded',
      message: 'Mock quota fault injection is active',
      resetAt: new Date(Date.now() + 60_000).toISOString(),
    };
  }
  if (domain === 'auth') {
    return {
      status: 401,
      code: 'unauthorized',
      message: 'Mock auth fault injection is active',
    };
  }
  return {
    status: 503,
    code: 'unavailable',
    message: `Mock fault injection is active for ${domain}`,
  };
}

export function mockDelay(baseMs = 20): Promise<void> {
  try {
    if (globalThis.__LIBREF_MOCK_NOWAIT__) return Promise.resolve();
  } catch {
    // A missing global only costs the fast path.
  }
  let base = baseMs;
  const override = Number(readParam('latency'));
  if (Number.isFinite(override) && override >= 0) base = override;
  const ms =
    currentScenario() === 'slow' ? Math.max(base, 400) : base;
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

export function mockRequestId(): string {
  return `mock-${Date.now().toString(36)}-${Math.floor(Math.random() * 0xffff).toString(36)}`;
}
