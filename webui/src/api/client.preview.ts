// Preview API client, active only in preview/mock modes via the Vite mode alias.
// It exposes the same `api()` signature as the real client, so pages, stores
// and the router guard run unchanged. Failures surface as the shared ApiError.
import { ApiError } from './client';
import type { ApiMethod, ApiOptions, ApiPath, ResponseOf } from './client';
import type { ApiErrorCode } from './types';
import { MockFailure, register, routeMock, type MockContext } from '../mock/index';
import { mockRequestId } from '../mock/scenario';
import { adminHandlers } from '../mock/handlers/admin';
import { catalogHandlers } from '../mock/handlers/catalog';
import { diagnosticsHandlers } from '../mock/handlers/diagnostics';
import { discoveryHandlers } from '../mock/handlers/discovery';
import { insightsHandlers } from '../mock/handlers/insights';
import { jobsHandlers } from '../mock/handlers/jobs';
import { reviewHandlers } from '../mock/handlers/review';

export { ApiError };

register({
  ...diagnosticsHandlers,
  ...catalogHandlers,
  ...insightsHandlers,
  ...discoveryHandlers,
  ...jobsHandlers,
  ...reviewHandlers,
  ...adminHandlers,
});

function readKey(): string {
  try {
    return localStorage.getItem('libref.api_key') || '';
  } catch {
    return '';
  }
}

export async function api<P extends ApiPath, M extends ApiMethod = 'GET'>(
  path: P,
  options: ApiOptions<P, M>,
): Promise<{ data: ResponseOf<P, M>; requestId: string }> {
  const loose = options as {
    method?: string;
    params?: Record<string, unknown>;
    pathParams?: Record<string, string | number>;
    body?: unknown;
    auth?: boolean;
  };
  const method = loose.method || 'GET';
  const authed = loose.auth !== false;
  const ctx: MockContext = {
    path: loose.pathParams || {},
    query: loose.params || {},
    body: loose.body,
    auth: authed,
    key: authed ? readKey() : '',
  };
  try {
    const { payload, requestId } = await routeMock(method, path, ctx);
    return { data: payload as ResponseOf<P, M>, requestId };
  } catch (err) {
    if (err instanceof MockFailure) {
      throw new ApiError(
        err.status,
        err.code as ApiErrorCode,
        err.detail,
        err.detail,
        mockRequestId(),
        err.resetAt,
      );
    }
    throw err;
  }
}
