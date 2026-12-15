import { isUtcTimestamp } from './activityApi.ts';
import { createApiTransport, hasKeys, isObject, isUuid, type Request } from './authApi.ts';
import type { DiscoveryResult } from './discoveryApi.ts';
import { formatCopenhagenTimestamp } from './publicationForm.ts';

const messages = {
  activity_confirmed: 'Your activity was confirmed.',
  activity_cancelled: 'Your activity was cancelled.',
  payment_failed: 'Payment collection for your enrollment failed.',
};

export type Notification = {
  id: string;
  type: keyof typeof messages;
  activity_id: string;
  created_at: string;
};

function isNotification(value: unknown): value is Notification {
  return isObject(value) && hasKeys(value, 'id', 'type', 'activity_id', 'created_at') &&
    isUuid(value.id) && isUuid(value.activity_id) && isUtcTimestamp(value.created_at) &&
    typeof value.type === 'string' && Object.hasOwn(messages, value.type);
}

export function createNotificationsApi(origin: string | undefined, fetch: Request) {
  const send = createApiTransport(origin, fetch);
  return {
    list(token: string, signal: AbortSignal): Promise<DiscoveryResult<Notification[]>> {
      return send('/api/v1/me/notifications', 200, (value): value is Notification[] =>
        Array.isArray(value) && value.every(isNotification) &&
        new Set(value.map(row => row.id)).size === value.length, status => {
        if (status === 401) return { reason: 'invalid-session' };
        if (status === 403) return { reason: 'role-forbidden' };
        return { reason: 'unexpected' };
      }, { token, signal });
    },
  };
}

export type NotificationsApi = ReturnType<typeof createNotificationsApi>;

export function notificationText(row: Notification) {
  let timestamp = 'Copenhagen time unavailable';
  try {
    timestamp = formatCopenhagenTimestamp(row.created_at);
  } catch {
    // Keep the notification readable when the device lacks Copenhagen time rules.
  }
  return { message: messages[row.type], timestamp };
}
