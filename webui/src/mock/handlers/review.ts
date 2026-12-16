// Mock handlers for the review queue and feedback threads.
import { faultFor, scenarioIsEmpty } from '../scenario';
import { getStore, requireScope, resolveIdentity } from '../store';
import { checkLimit, envelope, fail, numParam, textParam } from '../paging';
import { MockFailure, type MockRegistry } from '../index';
import type { MockContext } from '../index';

const AT = '2026-06-01T00:00:00Z';

function reviewFault(): void {
  const fault = faultFor('review');
  if (fault) throw new MockFailure(fault.status, fault.code, fault.message, fault.resetAt);
}

/** Feedback writes are quota-backed in the views: a review fault surfaces as quota there. */
function feedbackWriteFault(): void {
  const fault = faultFor('review');
  if (fault) {
    getStore().quotaDenials += 1;
    throw new MockFailure(429, 'quota_exceeded', 'Mock quota fault injection is active', fault.resetAt);
  }
}

function bodyOf(ctx: MockContext): Record<string, unknown> {
  return (ctx.body ?? {}) as Record<string, unknown>;
}

export const reviewHandlers: MockRegistry = {
  'GET /review': (ctx) => {
    reviewFault();
    requireScope(ctx, 'review:read');
    const limit = checkLimit(ctx.query.limit, 1, 500, 50);
    const rows = scenarioIsEmpty() ? [] : getStore().review.slice(0, limit);
    return envelope(rows);
  },

  'POST /review': (ctx) => {
    reviewFault();
    const body = bodyOf(ctx);
    const action = textParam(body.action) || 'list';
    if (action === 'list') {
      requireScope(ctx, 'review:read');
      const limit = checkLimit(body.limit, 1, 500, 50);
      return envelope(scenarioIsEmpty() ? [] : getStore().review.slice(0, limit));
    }
    requireScope(ctx, 'review:write');
    if (action !== 'approve' && action !== 'conflict' && action !== 'reopen') {
      fail(400, 'invalid_argument', `unknown review action: ${action}`);
    }
    const entityId = numParam(body.entity_id);
    if (Number.isNaN(entityId)) fail(400, 'invalid_argument', 'entity_id is required');
    const row = getStore().review.find((entry) => entry.entity_id === entityId);
    if (!row) fail(404, 'not_found', `unknown review: ${entityId}`);
    if (action === 'approve') {
      if (row.status !== 'pending') fail(409, 'review_conflict', `review ${entityId} is ${row.status}`);
      row.status = 'approved';
    } else if (action === 'conflict') {
      if (row.status !== 'pending') fail(409, 'review_conflict', `review ${entityId} is ${row.status}`);
      row.status = 'conflict';
    } else {
      if (row.status !== 'conflict') fail(409, 'review_conflict', `review ${entityId} is ${row.status}`);
      row.status = 'pending';
    }
    row.updated_at = AT;
    return { ok: true };
  },

  'GET /feedback': (ctx) => {
    reviewFault();
    const identity = resolveIdentity(ctx.key);
    if (!identity) fail(401, 'unauthorized', 'Authentication is required in enforced mode');
    const canReadAll = identity.scopes.includes('feedback:read');
    const canReadOwn = identity.scopes.includes('feedback:read:own');
    if (!canReadAll && !canReadOwn) {
      fail(403, 'missing_scope', 'missing scope: feedback:read');
    }
    const limit = checkLimit(ctx.query.limit, 1, 200, 50);
    const status = textParam(ctx.query.status);
    let rows = getStore().feedback.filter((item) => !status || item.status === status);
    if (!canReadAll) rows = rows.filter((item) => item.principal_id === identity.id);
    return envelope(scenarioIsEmpty() ? [] : rows.slice(0, limit));
  },

  'POST /feedback': (ctx) => {
    feedbackWriteFault();
    const identity = requireScope(ctx, 'feedback:write');
    const body = bodyOf(ctx);
    const text = textParam(body.body).trim();
    if (!text) fail(400, 'invalid_argument', 'body must not be empty');
    const store = getStore();
    const id = store.nextIds.feedback;
    store.nextIds.feedback += 1;
    const entityId = numParam(body.entity_id);
    const item = {
      id,
      tenant_id: identity.tenant_id || 'default',
      principal_id: identity.id ?? 1,
      entity_type: textParam(body.entity_type) || 'call_instance',
      entity_id: Number.isNaN(entityId) ? 0 : entityId,
      kind: textParam(body.kind) || 'general',
      body: text,
      status: 'open' as const,
      created_at: AT,
      resolved_by: null,
      resolved_at: null,
    };
    store.feedback.push(item);
    return { id, ok: true };
  },

  'POST /feedback/{feedback_id}/resolve': (ctx) => {
    feedbackWriteFault();
    const identity = requireScope(ctx, 'feedback:resolve');
    const id = numParam(ctx.path.feedback_id);
    const item = getStore().feedback.find((entry) => entry.id === id);
    if (!item) fail(404, 'not_found', `unknown feedback: ${String(ctx.path.feedback_id)}`);
    if (item.status === 'resolved') fail(409, 'review_conflict', `feedback ${id} is already resolved`);
    item.status = 'resolved';
    item.resolved_by = identity.id;
    item.resolved_at = AT;
    return { ok: true };
  },
};
