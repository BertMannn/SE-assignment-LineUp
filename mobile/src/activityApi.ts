import { hasKeys, isObject, isUuid } from './authApi.ts';

export const timestampFields = ['starts_at', 'ends_at', 'enrollment_deadline_at', 'cancellation_deadline_at'] as const;
export const sportSlug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export type Court = { id: string; label: string; kind: 'court' | 'field' };
export type Venue = { id: string; name: string; location: string };
export type ConfirmationStatus = 'pending' | 'confirmed' | 'payment_processing' | 'cancelled';
export type EnrollmentAvailability = 'available' | 'full' | 'closed' | 'payment_processing' | 'cancelled';
export type Activity = Record<typeof timestampFields[number], string> & {
  id: string; sport: string; court: Court; venue: Venue;
  minimum_participants: number; maximum_participants: number;
  participant_count: number; remaining_capacity: number; price_minor: number; currency: 'DKK';
  confirmation_status: ConfirmationStatus; enrollment_availability: EnrollmentAvailability;
};

export function isVenue(value: unknown): value is Venue {
  return isObject(value) && hasKeys(value, 'id', 'name', 'location') && isUuid(value.id) &&
    typeof value.name === 'string' && typeof value.location === 'string';
}

export function isCourt(value: unknown): value is Court {
  return isObject(value) && hasKeys(value, 'id', 'label', 'kind') && isUuid(value.id) &&
    typeof value.label === 'string' && (value.kind === 'court' || value.kind === 'field');
}

export function isUtcTimestamp(value: unknown): value is string {
  if (typeof value !== 'string' || !/^(?!0000)\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) {
    return false;
  }
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 19) === value.slice(0, 19);
}

function isNonnegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

export function isActivity(value: unknown): value is Activity {
  if (!isObject(value) || !hasKeys(value, 'id', 'sport', 'venue', 'court', ...timestampFields,
    'minimum_participants', 'maximum_participants', 'price_minor', 'participant_count',
    'remaining_capacity', 'currency', 'confirmation_status', 'enrollment_availability')) return false;

  const { minimum_participants: minimum, maximum_participants: maximum, participant_count: count,
    confirmation_status: confirmation, enrollment_availability: availability } = value;
  return isUuid(value.id) && typeof value.sport === 'string' && sportSlug.test(value.sport) &&
    isVenue(value.venue) && isCourt(value.court) && timestampFields.every(field => isUtcTimestamp(value[field])) &&
    isNonnegativeInteger(minimum) && minimum > 0 && isNonnegativeInteger(maximum) &&
    maximum >= minimum && maximum <= 2147483647 && isNonnegativeInteger(count) &&
    value.remaining_capacity === maximum - count && isNonnegativeInteger(value.price_minor) && value.currency === 'DKK' &&
    (confirmation === 'pending' || confirmation === 'confirmed' ||
      confirmation === 'payment_processing' || confirmation === 'cancelled') &&
    (availability === 'available' || availability === 'full' || availability === 'closed' ||
      availability === 'payment_processing' || availability === 'cancelled');
}
