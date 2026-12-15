import type { Activity } from './activityApi.ts';
import { activityTime, discoveryCard, enrollmentAvailabilityLabel } from './discoveryPresentation.ts';
import { publicationMessages } from './publicationForm.ts';
import type { PublicationResult } from './publicationApi.ts';

export function venueActivityCard(activity: Activity) {
  return {
    ...discoveryCard(activity),
    end: activityTime(activity.ends_at),
    minimum: activity.minimum_participants,
    availability: enrollmentAvailabilityLabel(activity.enrollment_availability),
  };
}

export function venueMonitoringMessage(result?: PublicationResult<Activity[]>): string | undefined {
  if (!result) return 'Loading venue activities…';
  if (result.ok) return result.data.length === 0 ? 'Your venue has no published activities yet.' : undefined;
  if (result.reason === 'role-forbidden') return 'Your account cannot monitor venue activities.';
  return publicationMessages[result.reason];
}
