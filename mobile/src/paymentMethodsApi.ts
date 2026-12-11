import { isUtcTimestamp } from './activityApi.ts';
import { createApiTransport, hasKeys, isObject, isUuid, type ApiResult, type Request } from './authApi.ts';

export type PaymentMethod = { id: string; kind: 'simulated'; registered_at: string };
type Failure = 'invalid-session' | 'role-forbidden' | 'simulator-unavailable' | 'unexpected';
export type MethodResult<T> = ApiResult<T, Failure>;
const path = '/api/v1/me/payment-methods';

function isMethod(value: unknown): value is PaymentMethod {
  return isObject(value) && hasKeys(value, 'id', 'kind', 'registered_at') &&
    isUuid(value.id) && value.kind === 'simulated' && isUtcTimestamp(value.registered_at);
}

function sortKey(method: PaymentMethod): string {
  const fraction = method.registered_at.match(/\.(\d+)/)?.[1] ?? '';
  return method.registered_at.slice(0, 19) + fraction.padEnd(6, '0') + method.id;
}

export function compareMethods(a: PaymentMethod, b: PaymentMethod): number {
  const first = sortKey(a);
  const second = sortKey(b);
  return first === second ? 0 : first < second ? -1 : 1;
}

function isList(value: unknown): value is PaymentMethod[] {
  return Array.isArray(value) && value.every(isMethod) &&
    new Set(value.map(method => method.id)).size === value.length &&
    value.every((method, index) => index === 0 || compareMethods(value[index - 1], method) < 0);
}

function classify(status: number, payload: unknown): { reason: Failure } {
  if (status === 401) return { reason: 'invalid-session' };
  if (isObject(payload) && isObject(payload.error) && typeof payload.error.message === 'string') {
    if (status === 403 && payload.error.code === 'ROLE_FORBIDDEN') return { reason: 'role-forbidden' };
    if (status === 503 && payload.error.code === 'SIMULATOR_UNAVAILABLE') return { reason: 'simulator-unavailable' };
  }
  return { reason: 'unexpected' };
}

export function createPaymentMethodsApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const send = createApiTransport(origin, fetch, timeoutMs);
  return {
    list: (token: string, signal?: AbortSignal): Promise<MethodResult<PaymentMethod[]>> =>
      send(path, 200, isList, classify, { token, signal }),
    register: (token: string, signal?: AbortSignal): Promise<MethodResult<PaymentMethod>> =>
      send(path, 201, isMethod, classify, { token, signal, body: {} }),
  };
}

export type PaymentMethodsApi = ReturnType<typeof createPaymentMethodsApi>;
