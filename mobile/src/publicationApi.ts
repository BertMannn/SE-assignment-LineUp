import { createApiTransport, hasKeys, isObject, isUuid, type ApiResult, type Request } from './authApi.ts';

export const timestampFields = ['starts_at', 'ends_at', 'enrollment_deadline_at', 'cancellation_deadline_at'] as const;
export const publicationFields = ['court_id', 'sport', ...timestampFields,
  'minimum_participants', 'maximum_participants', 'price_minor'] as const;
export type PublicationField = typeof publicationFields[number];
export type PublicationInput = Record<typeof timestampFields[number], string> & {
  court_id: string; sport: string; minimum_participants: number; maximum_participants: number; price_minor: number;
};
export type Court = { id: string; label: string; kind: 'court' | 'field' };
type Venue = { id: string; name: string; location: string };
export type Facilities = { venue: Venue; courts: Court[]; supported_sports: string[] };
export type Activity = Omit<PublicationInput, 'court_id'> & {
  id: string; court: Court; venue: Venue; participant_count: 0; remaining_capacity: number;
  currency: 'DKK'; confirmation_status: 'pending'; enrollment_availability: 'available' | 'closed';
};
type PublicationFailure = 'invalid-session' | 'role-forbidden' | 'venue-unavailable' |
  'court-not-found' | 'court-conflict' | 'validation' | 'unavailable' | 'uncertain' | 'busy' | 'assignment-changed';
export type PublicationResult<T> = ApiResult<T, PublicationFailure>;
export const sportSlug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

function isVenue(value: unknown): value is Venue {
  return isObject(value) && hasKeys(value, 'id', 'name', 'location') && isUuid(value.id) &&
    typeof value.name === 'string' && typeof value.location === 'string';
}

function isCourt(value: unknown): value is Court {
  return isObject(value) && hasKeys(value, 'id', 'label', 'kind') && isUuid(value.id) &&
    typeof value.label === 'string' && (value.kind === 'court' || value.kind === 'field');
}

function isFacilities(value: unknown): value is Facilities {
  return isObject(value) && hasKeys(value, 'venue', 'courts', 'supported_sports') && isVenue(value.venue) &&
    Array.isArray(value.courts) && value.courts.every(isCourt) &&
    new Set(value.courts.map(court => court.id)).size === value.courts.length &&
    Array.isArray(value.supported_sports) && value.supported_sports.every(sport => typeof sport === 'string');
}

function matchesUtc(value: unknown, sent: string): boolean {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) {
    return false;
  }
  const parsed = Date.parse(value);
  const fraction = (timestamp: string) =>
    (timestamp.match(/\.(\d{1,6})(?:Z|[+-]\d{2}:\d{2})$/)?.[1] ?? '').padEnd(6, '0');
  return Number.isFinite(parsed) && parsed === Date.parse(sent) &&
    new Date(parsed).toISOString().slice(0, 19) === value.slice(0, 19) &&
    fraction(value) === fraction(sent);
}

function matchesActivity(value: unknown, input: PublicationInput, venueId: string): value is Activity {
  return isObject(value) && hasKeys(value, 'id', 'sport', 'venue', 'court', ...timestampFields,
    'minimum_participants', 'maximum_participants', 'price_minor', 'participant_count',
    'remaining_capacity', 'currency', 'confirmation_status', 'enrollment_availability') &&
    isUuid(value.id) && isVenue(value.venue) && value.venue.id === venueId &&
    isCourt(value.court) && value.court.id === input.court_id && value.sport === input.sport &&
    timestampFields.every(field => matchesUtc(value[field], input[field])) &&
    value.minimum_participants === input.minimum_participants && value.maximum_participants === input.maximum_participants &&
    value.price_minor === input.price_minor && value.currency === 'DKK' && value.participant_count === 0 &&
    value.remaining_capacity === input.maximum_participants && value.confirmation_status === 'pending' &&
    (value.enrollment_availability === 'available' || value.enrollment_availability === 'closed');
}

function classify(status: number, payload: unknown): { reason: PublicationFailure | 'unexpected'; fields?: string[] } {
  if (status === 401) return { reason: 'invalid-session' };
  if (!isObject(payload) || !hasKeys(payload, 'error') || !isObject(payload.error) ||
      typeof payload.error.message !== 'string') return { reason: 'unexpected' };
  const { code, fields } = payload.error;
  if (status === 403 && code === 'ROLE_FORBIDDEN') return { reason: 'role-forbidden' };
  if (status === 403 && code === 'VENUE_ACCESS_DENIED') return { reason: 'venue-unavailable' };
  if (status === 404 && code === 'COURT_NOT_FOUND') return { reason: 'court-not-found' };
  if (status === 409 && code === 'COURT_TIME_CONFLICT') return { reason: 'court-conflict' };
  if (status === 422 && code === 'VALIDATION_ERROR') return {
    reason: 'validation', fields: isObject(fields) ? publicationFields.filter(field => Object.hasOwn(fields, field)) : [],
  };
  if (status === 503 && code === 'TEMPORARILY_UNAVAILABLE') return { reason: 'unavailable' };
  return { reason: 'unexpected' };
}

export function createPublicationApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const send = createApiTransport(origin, fetch, timeoutMs);
  return {
    venue(token: string, signal?: AbortSignal): Promise<PublicationResult<Facilities>> {
      return send('/api/v1/me/venue', 200, isFacilities, classify, { token, signal });
    },
    async publish(token: string, input: PublicationInput, venueId: string, signal?: AbortSignal): Promise<PublicationResult<Activity>> {
      if (signal?.aborted) return { ok: false, reason: 'cancelled' };
      const body = Object.fromEntries(publicationFields.map(field => [field, input[field]]));
      const result = await send('/api/v1/activities', 201,
        (value): value is Activity => matchesActivity(value, input, venueId), classify, { token, body, signal });
      if (!result.ok && ['cancelled', 'timeout', 'network', 'unexpected'].includes(result.reason)) {
        return { ok: false, reason: 'uncertain' };
      }
      return result;
    },
  };
}

export type PublicationApi = ReturnType<typeof createPublicationApi>;
