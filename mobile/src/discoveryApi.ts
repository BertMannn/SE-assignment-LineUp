import { isActivity, sportSlug, type Activity } from './activityApi.ts';
import { createApiTransport, hasKeys, isObject, isUuid, type ApiResult, type Request } from './authApi.ts';

type DiscoveryFailure = 'invalid-session' | 'role-forbidden' | 'validation' | 'not-found' | 'unavailable' | 'unexpected';
export type DiscoveryResult<T> = ApiResult<T, DiscoveryFailure>;
const path = '/api/v1/activities';

function classify(status: number, payload: unknown): { reason: DiscoveryFailure } {
  if (status === 401) return { reason: 'invalid-session' };
  if (!isObject(payload) || !hasKeys(payload, 'error') || !isObject(payload.error) ||
      typeof payload.error.message !== 'string') return { reason: 'unexpected' };
  const { code } = payload.error;
  if (status === 403 && code === 'ROLE_FORBIDDEN') return { reason: 'role-forbidden' };
  if (status === 404 && code === 'ACTIVITY_NOT_FOUND') return { reason: 'not-found' };
  if (status === 422 && code === 'VALIDATION_ERROR') return { reason: 'validation' };
  if ((status === 500 && code === 'INTERNAL_ERROR') || (status === 503 && code === 'TEMPORARILY_UNAVAILABLE')) {
    return { reason: 'unavailable' };
  }
  return { reason: 'unexpected' };
}

export function createDiscoveryApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const send = createApiTransport(origin, fetch, timeoutMs);
  return {
    async list(token: string, sport?: string, signal?: AbortSignal): Promise<DiscoveryResult<Activity[]>> {
      if (sport !== undefined && !sportSlug.test(sport)) return { ok: false, reason: 'validation' };
      const suffix = sport === undefined ? '' : `?sport=${encodeURIComponent(sport)}`;
      return send(path + suffix, 200, (value): value is Activity[] => Array.isArray(value) &&
        value.every(activity => isActivity(activity) && activity.enrollment_availability === 'available' &&
          (sport === undefined || activity.sport === sport)) &&
        new Set(value.map(activity => activity.id)).size === value.length, classify, { token, signal });
    },
    async detail(token: string, id: string, signal?: AbortSignal): Promise<DiscoveryResult<Activity>> {
      if (!isUuid(id)) return { ok: false, reason: 'validation' };
      return send(`${path}/${encodeURIComponent(id)}`, 200,
        (value): value is Activity => isActivity(value) && value.id === id, classify, { token, signal });
    },
  };
}

export type DiscoveryApi = ReturnType<typeof createDiscoveryApi>;
