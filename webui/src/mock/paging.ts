// Shared paging and limit helpers for the mock handlers.
// Limits mirror the backend pydantic bounds so frontend validation is exercised.
import { MockFailure } from './index';

export function fail(
  status: number,
  code: string,
  detail: string,
  resetAt?: string | null,
): never {
  throw new MockFailure(status, code, detail, resetAt ?? null);
}

export function checkLimit(
  value: unknown,
  min: number,
  max: number,
  fallback: number,
): number {
  if (value === undefined || value === null || value === '') return fallback;
  const parsed = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(parsed) || Math.floor(parsed) !== parsed) {
    fail(400, 'invalid_limit', `limit must be an integer between ${min} and ${max}`);
  }
  if (parsed < min || parsed > max) {
    fail(400, 'invalid_limit', `limit must be between ${min} and ${max}`);
  }
  return parsed;
}

export function checkOffset(value: unknown): number {
  if (value === undefined || value === null || value === '') return 0;
  const parsed = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) {
    fail(400, 'invalid_offset', 'offset must be non-negative');
  }
  return Math.floor(parsed);
}

export function paginate<T>(items: T[], limit: number, offset: number): T[] {
  return items.slice(offset, offset + limit);
}

export function envelope<T>(items: T[], degraded = false): {
  items: T[];
  degraded: boolean;
  count: number;
} {
  return { items, degraded, count: items.length };
}

/** Remove preview-only underscore tags from a seeded row before returning it. */
export function stripTags<T extends object>(row: T): Omit<T, `_${string}`> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(row)) {
    if (!key.startsWith('_')) out[key] = value;
  }
  return out as Omit<T, `_${string}`>;
}

export function stripAll<T extends object>(rows: T[]): Array<Omit<T, `_${string}`>> {
  return rows.map((row) => stripTags(row));
}

/** Query flags arrive as booleans from the preview client and strings over HTTP. */
export function truthy(value: unknown): boolean {
  return value === true || value === 'true' || value === '1';
}

/** Repeated query parameters arrive as arrays from the preview client. */
export function listParam(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((item) => String(item)).filter(Boolean);
  if (typeof value === 'string' && value) return [value];
  return [];
}

export function textParam(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

export function numParam(value: unknown): number {
  const parsed = typeof value === 'string' || typeof value === 'number' ? Number(value) : NaN;
  return Number.isFinite(parsed) ? Math.floor(parsed) : NaN;
}
