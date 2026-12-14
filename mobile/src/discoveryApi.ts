import { isActivity, isUtcTimestamp, sportSlug, type Activity } from './activityApi.ts';
import { createApiTransport, hasKeys, isObject, isUuid, type ApiResult, type Request } from './authApi.ts';

type DiscoveryFailure = 'invalid-session' | 'role-forbidden' | 'validation' | 'not-found' | 'unavailable' | 'unexpected';
export type DiscoveryResult<T> = ApiResult<T, DiscoveryFailure>;
export type DiscoveryFilters = { sport?: string; location?: string; date?: string };
const path = '/api/v1/activities';
// Match the API's Python str.strip() whitespace rules without trimming a location.
const blankLocation = /^[\t-\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$/;

export function discoveryFilterError({ sport, location, date }: DiscoveryFilters): string | undefined {
  if (sport !== undefined && !sportSlug.test(sport)) {
    return 'Enter a lowercase sport slug, such as badminton or table-tennis.';
  }
  if (location !== undefined && (blankLocation.test(location) || location.includes('\0') || /[\uD800-\uDFFF]/u.test(location))) {
    return 'Enter a valid venue location.';
  }
  if (date !== undefined && !isUtcTimestamp(`${date}T00:00:00Z`)) {
    return 'Enter a valid date in YYYY-MM-DD format.';
  }
}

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
    async list(token: string, filters: DiscoveryFilters = {}, signal?: AbortSignal): Promise<DiscoveryResult<Activity[]>> {
      if (discoveryFilterError(filters)) return { ok: false, reason: 'validation' };
      const { sport, location, date } = filters;
      const query = [
        sport === undefined ? '' : `sport=${encodeURIComponent(sport)}`,
        location === undefined ? '' : `location=${encodeURIComponent(location)}`,
        date === undefined ? '' : `date=${date}`,
      ].filter(Boolean).join('&');
      const suffix = query ? `?${query}` : '';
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
