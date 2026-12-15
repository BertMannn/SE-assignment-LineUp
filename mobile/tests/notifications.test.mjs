import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createNotificationsApi, notificationText } from '../src/notificationsApi.ts';
import { SessionController } from '../src/session.ts';

const origin = 'https://lineup.example.test';
const id = '45ff9cb2-37e8-47d3-bc17-c5eea0a9ef16';
const activityId = 'c2f78f0e-dcff-436e-a9a8-c83083347b57';
const row = { id, activity_id: activityId, type: 'activity_confirmed', created_at: '2099-01-15T17:00:00Z' };
const ok = data => ({ ok: true, data });

test('notification API reads owned records and rejects malformed rows', async () => {
  let data = [row];
  const api = createNotificationsApi(origin, async (url, options) => {
    assert.equal(url, origin + '/api/v1/me/notifications');
    assert.equal(options.headers.Authorization, 'Bearer fixture.access.token');
    return { status: 200, json: async () => ({ data }) };
  });
  const load = () => api.list('fixture.access.token', new AbortController().signal);
  assert.deepEqual(await load(), ok([row]));
  data = [];
  assert.deepEqual(await load(), ok([]));
  data = [{ ...row, type: 'refund' }];
  assert.deepEqual(await load(), { ok: false, reason: 'unexpected' });
});

test('notification presentation distinguishes approved events and shows Copenhagen time', () => {
  for (const [type, message] of [
    ['activity_confirmed', 'Your activity was confirmed.'],
    ['activity_cancelled', 'Your activity was cancelled.'],
    ['payment_failed', 'Payment collection for your enrollment failed.'],
  ]) {
    assert.deepEqual(notificationText({ ...row, type }), { message, timestamp: '2099-01-15 18:00 (UTC+01:00)' });
  }
});

test('a replaced refresh and previous account cannot deliver notifications', async () => {
  let account = { id, email: 'player@example.test', role: 'player', authorized_venue_id: null };
  const pending = [];
  const session = new SessionController(
    { async me() { return ok(account); } },
    { async read() { return { token: 'fixture.access.token', expiresAt: 4_000_000 }; } },
    { now: () => 0, schedule: () => () => {} }, undefined, undefined, undefined, undefined,
    { list: () => new Promise(resolve => pending.push(resolve)) },
  );
  await session.restore();
  const cancelled = new AbortController();
  const old = session.loadNotifications(cancelled.signal);
  cancelled.abort();
  const current = session.loadNotifications(new AbortController().signal);
  pending[1](ok([row]));
  pending[0](ok([]));
  assert.deepEqual(await current, ok([row]));
  assert.deepEqual(await old, { ok: false, reason: 'cancelled' });

  const previousAccount = session.loadNotifications(new AbortController().signal);
  account = { ...account, id: activityId, role: 'venue_manager' };
  await session.restore();
  pending[2](ok([row]));
  assert.deepEqual(await previousAccount, { ok: false, reason: 'cancelled' });
  assert.deepEqual(await session.loadNotifications(new AbortController().signal), { ok: false, reason: 'cancelled' });
});
