// Mock request router for mock mode (selected by the Vite mode alias).
// Handlers register under exact OpenAPI path templates, so lookups are exact
// string matches with no URL parsing. Unknown endpoints fail loudly instead of
// returning an empty success. Failures travel as MockFailure and are translated
// to the shared ApiError by the mock client entry, never here.
import { mockDelay, scenarioWantsError } from './scenario';
import { mockRequestId } from './scenario';
import { getStore } from './store';

export interface MockContext {
  path: Record<string, string | number>;
  query: Record<string, unknown>;
  body?: unknown;
  auth: boolean;
  key: string;
}

export type MockHandler = (ctx: MockContext) => unknown | Promise<unknown>;

export type MockRegistry = Record<string, MockHandler>;

/** Transport-agnostic failure; the mock client maps it onto ApiError. */
export class MockFailure extends Error {
  status: number;
  code: string;
  detail: string;
  resetAt: string | null;

  constructor(status: number, code: string, detail: string, resetAt?: string | null) {
    super(detail);
    this.name = 'MockFailure';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.resetAt = resetAt ?? null;
  }
}

const registry = new Map<string, MockHandler>();

export function register(handlers: MockRegistry): void {
  for (const [key, handler] of Object.entries(handlers)) {
    if (registry.has(key)) {
      throw new Error(`[Mock] Duplicate handler registered for ${key}`);
    }
    registry.set(key, handler);
  }
}

export function registeredKeys(): string[] {
  return [...registry.keys()].sort();
}

export interface MockResult {
  payload: unknown;
  requestId: string;
}

export async function routeMock(
  method: string,
  pathTemplate: string,
  ctx: MockContext,
): Promise<MockResult> {
  if (scenarioWantsError()) {
    throw new MockFailure(503, 'unavailable', 'Mock error scenario is active');
  }
  const handler = registry.get(`${method} ${pathTemplate}`);
  if (!handler) {
    throw new MockFailure(404, 'not_found', `No mock for ${method} ${pathTemplate}`);
  }
  await mockDelay();
  getStore().requestCount += 1;
  const payload = await handler(ctx);
  return { payload, requestId: mockRequestId() };
}
