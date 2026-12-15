import type { Activity, ConfirmationStatus, EnrollmentAvailability } from './activityApi.ts';
import type { DiscoveryError } from './discovery.ts';
import type { DiscoveryFilters } from './discoveryApi.ts';
import { formatCopenhagenTimestamp, formatPrice } from './publicationForm.ts';

const confirmations: Record<ConfirmationStatus, string> = {
  pending: 'Pending', confirmed: 'Confirmed', payment_processing: 'Payment processing', cancelled: 'Cancelled',
};

const enrollment: Record<EnrollmentAvailability, { label: string; message: string }> = {
  available: { label: 'Available', message: '' },
  full: { label: 'Full', message: 'All places are currently held.' },
  payment_processing: { label: 'Payment processing', message: 'Enrollment is paused during initial payment processing.' },
  closed: { label: 'Closed', message: 'The enrollment deadline has passed.' },
  cancelled: { label: 'Cancelled', message: 'This activity has been cancelled.' },
};

export const discoveryMessages: Record<DiscoveryError, string> = {
  configuration: 'Set an HTTPS backend address to continue.',
  cancelled: 'The request was cancelled. Try again.',
  timeout: 'The backend did not respond in time. Try again.',
  unexpected: 'The backend returned an unexpected activity response. Try again.',
  network: 'Unable to reach the backend over HTTPS. Check your connection and try again.',
  'invalid-session': 'Your session has ended. Sign in again.',
  'role-forbidden': 'Discovery is available to Player accounts.',
  validation: 'Check the activity or filters and try again.',
  'not-found': 'This activity could not be found. Return to Discover to see the current list.',
  unavailable: 'The activity service is temporarily unavailable. Try again shortly.',
};

export function discoveryEmptyMessage({ sport, location, date }: DiscoveryFilters = {}): string {
  if (location || date) return 'No available activities match these filters.';
  return sport ? 'No available activities match this sport.' : 'No activities are currently available.';
}

export function fullCapacityRow(activity: Activity): readonly [string, string] | undefined {
  if (activity.enrollment_availability === 'full') return ['Enrollment availability', 'Full'];
  if (activity.remaining_capacity <= 0) return ['Capacity', 'Full'];
}

export function activityTime(value: string): string {
  try {
    return formatCopenhagenTimestamp(value);
  } catch {
    return 'Copenhagen time unavailable';
  }
}

export function enrollmentAvailabilityLabel(status: EnrollmentAvailability): string {
  return enrollment[status].label;
}

export function discoveryCard(activity: Activity) {
  return {
    sport: activity.sport.split('-').map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(' '),
    venue: activity.venue.name,
    location: activity.venue.location,
    court: `${activity.court.label} (${activity.court.kind})`,
    start: activityTime(activity.starts_at),
    price: formatPrice(activity.price_minor),
    participants: `${activity.participant_count} / ${activity.maximum_participants}`,
    confirmation: confirmations[activity.confirmation_status],
  };
}

export function discoveryDetails(activity: Activity) {
  const card = discoveryCard(activity);
  const availability = enrollment[activity.enrollment_availability];
  const capacity = fullCapacityRow(activity);
  const rows = [
    ['Venue', card.venue], ['Location', card.location], ['Court or field', card.court],
    ['Start', card.start], ['End', activityTime(activity.ends_at)],
    ['Enrollment deadline', activityTime(activity.enrollment_deadline_at)],
    ['Cancellation deadline', activityTime(activity.cancellation_deadline_at)],
    ['Minimum required participants', String(activity.minimum_participants)],
    ['Maximum participant capacity', String(activity.maximum_participants)],
    ['Current participant count', String(activity.participant_count)],
    ['Remaining capacity', String(activity.remaining_capacity)], ['Price per player', card.price],
    ['Confirmation status', card.confirmation], ['Enrollment availability', availability.label],
    ...(capacity?.[0] === 'Capacity' ? [capacity] : []),
  ] as const;
  return { title: card.sport, rows, notice: availability.message, joinDisabled: activity.enrollment_availability !== 'available' };
}
