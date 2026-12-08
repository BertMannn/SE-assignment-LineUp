import { publicationFields, sportSlug, timestampFields, type Court, type PublicationField, type PublicationInput,
  type PublicationResult } from './publicationApi.ts';

export type TimeField = typeof timestampFields[number];
export type WallTime = { date: string; time: string; offset?: string };
export type Draft = {
  court_id: string; sport: string; minimum_participants: string; maximum_participants: string; price_minor: string;
} & Record<TimeField, WallTime>;
export const timeLabels: Record<TimeField, string> = {
  starts_at: 'Start', ends_at: 'End', enrollment_deadline_at: 'Enrollment deadline',
  cancellation_deadline_at: 'Cancellation deadline',
};
export const publicationLabels: Record<PublicationField, string> = {
  ...timeLabels, court_id: 'Court or field', sport: 'Sport', minimum_participants: 'Minimum required participants',
  maximum_participants: 'Maximum participant capacity', price_minor: 'Price per player (DKK)',
};
type Failure = Extract<PublicationResult<unknown>, { ok: false }>;
export const publicationMessages: Record<Failure['reason'], string> = {
  configuration: 'Set an HTTPS backend address to continue.',
  cancelled: 'The request was cancelled.',
  timeout: 'The venue did not load in time.',
  unexpected: 'The backend returned an unexpected venue response.',
  network: 'Unable to reach the backend over HTTPS.',
  'invalid-session': 'Your session has ended. Sign in again.',
  'role-forbidden': 'Your account cannot publish activities.',
  'venue-unavailable': 'Your assigned venue is unavailable.',
  'court-not-found': 'This court is no longer available for your venue. Select a current court.',
  'court-conflict': 'This court already has an activity in that time slot.',
  validation: 'Check the highlighted publication details.',
  unavailable: 'The service is temporarily unavailable.',
  uncertain: 'The activity may already have been published. Check with your venue before attempting another publication.',
  busy: 'Publication is already in progress.',
  'assignment-changed': 'Your venue assignment changed. Refresh your venue information.',
};
export function emptyDraft(): Draft {
  return {
    court_id: '', sport: '', minimum_participants: '', maximum_participants: '', price_minor: '',
    starts_at: { date: '', time: '' }, ends_at: { date: '', time: '' },
    enrollment_deadline_at: { date: '', time: '' }, cancellation_deadline_at: { date: '', time: '' },
  };
}

const minute = 60_000;
const day = 1440 * minute;
let formatter: Intl.DateTimeFormat | undefined;

function wallFromParts(format: Intl.DateTimeFormat, instant: number): string {
  const parts = Object.fromEntries(format.formatToParts(instant).map(part => [part.type, part.value]));
  return `${parts.year.padStart(4, '0')}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}`;
}

function copenhagenWall(instant: number): string {
  if (!formatter) {
    const format = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Europe/Copenhagen', calendar: 'gregory', numberingSystem: 'latn', hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
    });
    // Fail closed on runtimes that ignore timeZone or lack the Copenhagen rules.
    if (wallFromParts(format, Date.UTC(2026, 0, 15, 11)) !== '2026-01-15T12:00:00' ||
        wallFromParts(format, Date.UTC(2026, 6, 15, 22)) !== '2026-07-16T00:00:00') {
      throw new Error('Copenhagen time zone rules are unavailable');
    }
    formatter = format;
  }
  return wallFromParts(formatter, instant);
}

function offsetText(offset: number): string {
  const minutes = Math.abs(offset / minute);
  return `${offset < 0 ? '-' : '+'}${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
}

export function copenhagenOptions(date: string, time: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith('0000') || !/^\d{2}:\d{2}$/.test(time)) {
    return { kind: 'invalid' } as const;
  }
  const wall = `${date}T${time}:00`;
  const nominal = Date.parse(wall + 'Z');
  if (!Number.isFinite(nominal) || new Date(nominal).toISOString().slice(0, 19) !== wall) {
    return { kind: 'invalid' } as const;
  }
  try {
    // Sample both sides of any Copenhagen clock change, then require an exact wall-time round trip.
    const offsets = new Set([nominal - day, nominal, nominal + day].map(instant =>
      Date.parse(copenhagenWall(instant) + 'Z') - instant));
    const choices = [...offsets].filter(offset => Number.isInteger(offset / minute)).flatMap(offset => {
      const instant = nominal - offset;
      const utc = new Date(instant).toISOString();
      if (!/^(?!0000)\d{4}-/.test(utc) || copenhagenWall(instant) !== wall) return [];
      const suffix = offsetText(offset);
      return [{ instant, offset: suffix, timestamp: wall + suffix }];
    }).sort((a, b) => a.instant - b.instant);
    return { kind: 'valid', choices } as const;
  } catch {
    return { kind: 'unsupported' } as const;
  }
}

export function minorUnits(text: string): number | undefined {
  const [whole, fraction = ''] = text.trim().split(/[.,]/);
  if (!/^\d+(?:[.,]\d{1,2})?$/.test(text.trim())) return undefined;
  const value = Number(whole + fraction.padEnd(2, '0'));
  return Number.isSafeInteger(value) ? value : undefined;
}

export function formatPrice(price: number): string {
  const digits = String(price).padStart(3, '0');
  return `${digits.slice(0, -2)}.${digits.slice(-2)} DKK`;
}

export function formatCopenhagenTimestamp(value: string): string {
  const instant = Date.parse(value);
  const wall = copenhagenWall(instant);
  const offset = offsetText(Date.parse(wall + 'Z') - Math.floor(instant / 1000) * 1000);
  return `${wall.slice(0, 10)} ${wall.slice(11, 16)} (UTC${offset})`;
}

function participants(text: string): number | undefined {
  const value = Number(text.trim());
  return /^\d+$/.test(text.trim()) && Number.isInteger(value) && value >= 1 && value <= 2147483647
    ? value : undefined;
}

export type FieldErrors = Partial<Record<PublicationField, string>>;
export type PublicationEditor = {
  phase: 'venue' | 'form' | 'review';
  draft: Draft;
  review?: PublicationInput;
  errors: FieldErrors;
  feedback?: string;
};

export function emptyPublicationEditor(): PublicationEditor {
  return { phase: 'venue', draft: emptyDraft(), errors: {} };
}

export function failedPublicationEditor(editor: PublicationEditor, failure: Failure): PublicationEditor {
  const { reason, fields } = failure;
  const feedback = reason === 'unavailable'
    ? `${publicationMessages.unavailable} ${publicationMessages.uncertain}` : publicationMessages[reason];
  const errors = reason === 'validation' ? Object.fromEntries(publicationFields
    .filter(field => fields?.includes(field)).map(field => [field, `Check ${publicationLabels[field].toLowerCase()}.`])) : {};
  return { ...editor, phase: 'form', review: undefined, feedback, errors };
}

export function validateDraft(draft: Draft, courts: readonly Court[]):
  { ok: false; errors: FieldErrors } | { ok: true; input: PublicationInput } {
  const errors: FieldErrors = {};
  const sport = draft.sport.trim();
  if (!sportSlug.test(sport)) errors.sport = 'Enter a lowercase sport slug, for example five-a-side.';
  if (!courts.some(court => court.id === draft.court_id)) errors.court_id = 'Select a court or field from your venue.';
  const min = participants(draft.minimum_participants);
  const max = participants(draft.maximum_participants);
  const price = minorUnits(draft.price_minor);
  if (min === undefined) errors.minimum_participants = 'Enter a whole number from 1 to 2,147,483,647.';
  if (max === undefined) errors.maximum_participants = 'Enter a whole number from 1 to 2,147,483,647.';
  if (min !== undefined && max !== undefined && min > max) errors.maximum_participants = 'Maximum must be at least the minimum.';
  if (price === undefined) errors.price_minor = 'Enter a nonnegative DKK amount with up to two decimals, within the supported range.';

  const resolved = Object.fromEntries(timestampFields.map(field => {
    const { date, time, offset } = draft[field];
    const options = copenhagenOptions(date, time);
    if (options.kind === 'invalid') errors[field] = 'Enter a valid date (YYYY-MM-DD) and time (HH:MM).';
    else if (options.kind === 'unsupported') errors[field] = 'Copenhagen time zone data is unavailable on this device.';
    else {
      const { choices } = options;
      if (choices.length === 0) errors[field] = 'This local time does not exist in Copenhagen.';
      else if (choices.length === 1) return [field, choices[0]];
      else {
        const selected = choices.find(choice => choice.offset === offset);
        if (selected) return [field, selected];
        errors[field] = 'Choose the first or second occurrence of this Copenhagen time.';
      }
    }
    return [field, undefined];
  })) as Record<TimeField, { instant: number; timestamp: string } | undefined>;
  const { starts_at, ends_at, enrollment_deadline_at, cancellation_deadline_at } = resolved;
  if (starts_at && ends_at && ends_at.instant <= starts_at.instant) errors.ends_at = 'End must be after the start.';
  for (const field of ['enrollment_deadline_at', 'cancellation_deadline_at'] as const) {
    const deadline = resolved[field];
    if (deadline && starts_at && deadline.instant > starts_at.instant) errors[field] = 'Deadline must be at or before the start.';
  }
  if (Object.keys(errors).length || min === undefined || max === undefined || price === undefined ||
      !starts_at || !ends_at || !enrollment_deadline_at || !cancellation_deadline_at) return { ok: false, errors };
  return { ok: true, input: {
    court_id: draft.court_id, sport, minimum_participants: min, maximum_participants: max, price_minor: price,
    starts_at: starts_at.timestamp, ends_at: ends_at.timestamp,
    enrollment_deadline_at: enrollment_deadline_at.timestamp, cancellation_deadline_at: cancellation_deadline_at.timestamp,
  } };
}
