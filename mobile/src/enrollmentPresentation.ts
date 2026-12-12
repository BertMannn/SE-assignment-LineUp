import type { Activity } from './activityApi.ts';
import type { Enrollment } from './enrollmentApi.ts';

export function collectionNotice(activity: Pick<Activity, 'confirmation_status' | 'minimum_participants'>): string {
  if (activity.confirmation_status === 'confirmed') return 'Payment collection starts immediately after acceptance.';
  const minimum = activity.minimum_participants;
  return minimum === 1
    ? 'Payment collection starts when 1 player holds a place.'
    : `Payment collection starts when ${minimum} players hold places.`;
}

const participation = {
  holding_place: 'Holding place', cancelled_by_player: 'Cancelled by player',
  removed_for_payment_failure: 'Removed for payment failure', cancelled_by_activity: 'Cancelled by activity',
};
const payment = {
  pending: 'Pending', processing: 'Processing', successful: 'Successful',
  failed: 'Failed', reversed: 'Reversed', refunded: 'Refunded',
};
const adjustment = {
  requested: 'Requested', resolving: 'Resolving', succeeded: 'Succeeded', needs_attention: 'Needs attention',
};

export function enrollmentStatus(row: Enrollment) {
  const item = row.payment.adjustment;
  const adjustmentText = item ? `${item.kind === 'refund' ? 'Refund' : 'Reversal'}: ${adjustment[item.status]}` : undefined;
  const notice = item?.status === 'needs_attention' ? 'The adjustment is still outstanding. Refresh to check its status.'
    : row.payment.status === 'processing' ? (item ? 'The adjustment is in progress.' : 'Payment is still processing.')
    : row.participation_status === 'cancelled_by_player' && row.payment.status === 'pending'
      ? 'No charge was collected for this enrollment.'
    : undefined;
  return { participation: participation[row.participation_status], payment: payment[row.payment.status], adjustmentText, notice };
}
