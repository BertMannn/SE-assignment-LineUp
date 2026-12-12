import { isActivity, isUtcTimestamp, type Activity } from './activityApi.ts';
import { createApiTransport, hasKeys, isObject, isUuid, type ApiResult, type Request } from './authApi.ts';

const participation = ['holding_place', 'cancelled_by_player', 'removed_for_payment_failure', 'cancelled_by_activity'] as const;
const payment = ['pending', 'processing', 'successful', 'failed', 'reversed', 'refunded'] as const;
const adjustment = ['requested', 'resolving', 'succeeded', 'needs_attention'] as const;

export type Enrollment = {
  id: string;
  activity: Activity;
  payment_method_id: string;
  accepted_at: string;
  ended_at: string | null;
  participation_status: typeof participation[number];
  cancellation_allowed: boolean;
  payment: {
    status: typeof payment[number];
    adjustment: { kind: 'refund' | 'reversal'; status: typeof adjustment[number] } | null;
  };
};
export type JoinIntent = { id: string; activityId: string; methodId: string };
export const isEnrollmentId = (id: unknown): id is string =>
  isUuid(id) && id[14] === '4' && /^[89ab]$/.test(id.charAt(19));

export function isJoinIntent(value: unknown): value is JoinIntent {
  return isObject(value) && hasKeys(value, 'id', 'activityId', 'methodId') &&
    isEnrollmentId(value.id) && isUuid(value.activityId) && isUuid(value.methodId);
}

export function isEnrollment(value: unknown): value is Enrollment {
  if (!isObject(value) || !hasKeys(value, 'id', 'activity', 'payment_method_id', 'accepted_at',
    'ended_at', 'participation_status', 'cancellation_allowed', 'payment') || !isUuid(value.id) ||
    !isActivity(value.activity) || !isUuid(value.payment_method_id) || !isUtcTimestamp(value.accepted_at) ||
    !(participation as readonly unknown[]).includes(value.participation_status) ||
    typeof value.cancellation_allowed !== 'boolean') return false;
  if (value.participation_status === 'holding_place' ? value.ended_at !== null : !isUtcTimestamp(value.ended_at)) {
    return false;
  }
  const status = value.payment;
  if (!isObject(status) || !hasKeys(status, 'status', 'adjustment') ||
    !(payment as readonly unknown[]).includes(status.status)) return false;
  const item = status.adjustment;
  if (item === null) return status.status !== 'reversed' && status.status !== 'refunded';
  return isObject(item) && hasKeys(item, 'kind', 'status') && (item.kind === 'refund' || item.kind === 'reversal') &&
    (adjustment as readonly unknown[]).includes(item.status) &&
    status.status === (item.status === 'succeeded' ? (item.kind === 'refund' ? 'refunded' : 'reversed') : 'processing');
}

const codes = {
  MALFORMED_JSON: 400, ROLE_FORBIDDEN: 403, ACTIVITY_NOT_FOUND: 404, PAYMENT_METHOD_NOT_FOUND: 404,
  ENROLLMENT_NOT_FOUND: 404, ENROLLMENT_ID_CONFLICT: 409, ALREADY_ENROLLED: 409, ACTIVITY_FULL: 409,
  ENROLLMENT_CLOSED: 409, ACTIVITY_PAYMENT_PROCESSING: 409, ACTIVITY_CANCELLED: 409, VALIDATION_ERROR: 422,
  CANCELLATION_DEADLINE_PASSED: 409, ENROLLMENT_NOT_CANCELLABLE: 409,
  INTERNAL_ERROR: 500, TEMPORARILY_UNAVAILABLE: 503,
} as const;
type Failure = keyof typeof codes | 'invalid-session';
export type EnrollmentResult<T> = ApiResult<T, Failure>;
export type EnrollmentFailure = Extract<EnrollmentResult<never>, { ok: false }>['reason'];
const history = '/api/v1/me/enrollments';

function classify(operation: 'join' | 'cancel' | 'detail' | 'list', status: number, payload: unknown): { reason: Failure | 'unexpected' } {
  if (status === 401) return { reason: 'invalid-session' };
  if (isObject(payload) && hasKeys(payload, 'error') && isObject(payload.error) &&
      typeof payload.error.message === 'string' && typeof payload.error.code === 'string' &&
      Object.hasOwn(codes, payload.error.code) && codes[payload.error.code as keyof typeof codes] === status) {
    const code = payload.error.code as keyof typeof codes;
    if (status === 404) {
      if ((operation === 'detail' || operation === 'cancel') && code === 'ENROLLMENT_NOT_FOUND') return { reason: code };
      if (operation !== 'join' || code === 'ENROLLMENT_NOT_FOUND') return { reason: 'unexpected' };
    }
    if (status === 409) {
      const cancellationCode = code === 'CANCELLATION_DEADLINE_PASSED' || code === 'ENROLLMENT_NOT_CANCELLABLE';
      if (operation === 'cancel' ? !cancellationCode && code !== 'ACTIVITY_PAYMENT_PROCESSING'
        : operation !== 'join' || cancellationCode) return { reason: 'unexpected' };
    }
    if (status === 400 && operation !== 'join' && operation !== 'cancel') return { reason: 'unexpected' };
    return { reason: code };
  }
  return { reason: 'unexpected' };
}

export function createEnrollmentApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const send = createApiTransport(origin, fetch, timeoutMs);
  return {
    join(token: string, intent: JoinIntent, signal?: AbortSignal): Promise<EnrollmentResult<Enrollment>> {
      if (!isJoinIntent(intent)) return Promise.resolve({ ok: false, reason: 'VALIDATION_ERROR' });
      return send(`/api/v1/activities/${intent.activityId}/enrollments/${intent.id}`, [200, 201],
        (value, response): value is Enrollment => isEnrollment(value) && value.id === intent.id &&
          value.activity.id === intent.activityId && value.payment_method_id === intent.methodId &&
          (response.status === 200 || response.headers?.get('Location') === `${history}/${intent.id}`),
        (status, payload) => classify('join', status, payload),
        { token, body: { payment_method_id: intent.methodId }, method: 'PUT', signal });
    },
    list(token: string, signal?: AbortSignal): Promise<EnrollmentResult<Enrollment[]>> {
      return send(history, 200, (value): value is Enrollment[] =>
        Array.isArray(value) && value.every(isEnrollment) && new Set(value.map(item => item.id)).size === value.length,
      (status, payload) => classify('list', status, payload), { token, signal });
    },
    detail(token: string, id: string, signal?: AbortSignal): Promise<EnrollmentResult<Enrollment>> {
      if (!isUuid(id)) return Promise.resolve({ ok: false, reason: 'VALIDATION_ERROR' });
      return send(`${history}/${id}`, 200, (value): value is Enrollment => isEnrollment(value) && value.id === id,
        (status, payload) => classify('detail', status, payload), { token, signal });
    },
    cancel(token: string, id: string, signal?: AbortSignal): Promise<EnrollmentResult<Enrollment>> {
      if (!isUuid(id)) return Promise.resolve({ ok: false, reason: 'VALIDATION_ERROR' });
      return send(`${history}/${id}/cancellation`, 200, (value): value is Enrollment =>
        isEnrollment(value) && value.id === id && value.participation_status === 'cancelled_by_player',
      (status, payload) => classify('cancel', status, payload), { token, body: {}, signal });
    },
  };
}

export type EnrollmentApi = ReturnType<typeof createEnrollmentApi>;
