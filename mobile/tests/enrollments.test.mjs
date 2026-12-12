import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createEnrollmentApi, isEnrollment, isEnrollmentId } from '../src/enrollmentApi.ts';
import { collectionNotice, enrollmentStatus } from '../src/enrollmentPresentation.ts';
import { createEnrollmentStorage } from '../src/enrollmentStorage.ts';
import { canRequestCancellation, EnrollmentController, selectedJoinMethod, shouldPoll } from '../src/enrollments.ts';
import { SessionController } from '../src/session.ts';

const uuid = n => `12345678-1234-4321-8765-${String(n).padStart(12, '0')}`;
const owner = uuid(1), other = uuid(2), token = 'example.access.token';
const origin = 'https://lineup.example.test';
const timestamp = '2099-01-15T17:00:00Z';
const activity = {
  id: uuid(3), sport: 'badminton', venue: { id: uuid(4), name: 'Harbor', location: 'Odense' },
  court: { id: uuid(5), label: 'Hall', kind: 'court' },
  starts_at: timestamp, ends_at: '2099-01-15T18:00:00Z', enrollment_deadline_at: '2099-01-15T16:00:00Z',
  cancellation_deadline_at: '2099-01-15T15:00:00Z', minimum_participants: 2, maximum_participants: 4,
  participant_count: 1, remaining_capacity: 3, price_minor: 5050, currency: 'DKK',
  confirmation_status: 'pending', enrollment_availability: 'available',
};
const method = { id: uuid(6), kind: 'simulated', registered_at: timestamp };
const methods = { phase: 'idle', selected: method.id, methods: [method] };
const intent = { id: uuid(7), activityId: activity.id, methodId: method.id };
const enrollment = {
  id: intent.id, activity, payment_method_id: method.id, accepted_at: timestamp, ended_at: null,
  participation_status: 'holding_place', cancellation_allowed: true, payment: { status: 'pending', adjustment: null },
};
const ok = data => ({ ok: true, data });
const failed = reason => ({ ok: false, reason });
const settle = () => new Promise(resolve => setImmediate(resolve));
function defer() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
function http(status, body, location) {
  return { status, headers: new Headers(location ? { Location: location } : {}), json: async () => body };
}
function memory() {
  const entries = new Map();
  return {
    get: async key => entries.get(key) ?? null,
    set: async (key, value) => { entries.set(key, value); },
    remove: async key => { entries.delete(key); },
  };
}
function fixture(overrides = {}, storage = createEnrollmentStorage(origin, memory()), identity = () => intent.id) {
  const timers = new Map();
  const controller = new EnrollmentController(storage, identity, (delay, run) => {
    timers.set(run, delay);
    return () => timers.delete(run);
  });
  const access = {
    owner, list: async () => ok([]), detail: async () => failed('ENROLLMENT_NOT_FOUND'),
    join: async () => ok(enrollment), ...overrides,
  };
  controller.setVisibility(false, true);
  controller.setAccess(access);
  return { controller, access, timers, storage };
}
function tick(timers) {
  const run = timers.keys().next().value;
  timers.delete(run);
  run();
}

const cancelledEnrollment = {
  ...enrollment, ended_at: timestamp, cancellation_allowed: false, participation_status: 'cancelled_by_player',
  activity: { ...activity, participant_count: 0, remaining_capacity: 4 },
};
const pendingRefund = {
  ...cancelledEnrollment, activity: { ...cancelledEnrollment.activity, confirmation_status: 'confirmed' },
  payment: { status: 'processing', adjustment: { kind: 'refund', status: 'requested' } },
};
const completedRefund = { ...pendingRefund, payment: { status: 'refunded', adjustment: { kind: 'refund', status: 'succeeded' } } };

async function openCancellation(overrides = {}) {
  const setup = fixture({ detail: async () => ok(enrollment), ...overrides });
  setup.controller.open(intent.id);
  setup.controller.setVisibility(true, true);
  await settle();
  return setup;
}

test('cancellation POST sends an empty object, checks terminal identity and classifies approved errors', async () => {
  const api = createEnrollmentApi(origin, async (url, options) => {
    assert.equal(url, `${origin}/api/v1/me/enrollments/${intent.id}/cancellation`);
    assert.equal(options.method, 'POST');
    assert.equal(options.body, '{}');
    assert.equal(options.headers.Authorization, `Bearer ${token}`);
    return http(200, { data: cancelledEnrollment });
  });
  assert.deepEqual(await api.cancel(token, intent.id), ok(cancelledEnrollment));
  assert.deepEqual(await createEnrollmentApi(origin, async () => http(200, { data: enrollment }))
    .cancel(token, intent.id), failed('unexpected'));
  for (const [status, code] of [[404, 'ENROLLMENT_NOT_FOUND'], [409, 'CANCELLATION_DEADLINE_PASSED'],
    [409, 'ACTIVITY_PAYMENT_PROCESSING'], [409, 'ENROLLMENT_NOT_CANCELLABLE'], [503, 'TEMPORARILY_UNAVAILABLE']]) {
    const reject = createEnrollmentApi(origin, async () => http(status, { error: { code, message: 'Public error.' } }));
    assert.deepEqual(await reject.cancel(token, intent.id), failed(code));
  }
});

test('confirmation can be dismissed, and an ineligible or unconfirmed action cannot submit', async () => {
  const { controller, access } = await openCancellation({ cancel: async () => assert.fail('Unexpected cancellation') });
  assert.equal(canRequestCancellation(controller.getSnapshot()), true);
  await controller.confirmCancellation(() => {});
  controller.requestCancellation();
  assert.equal(controller.getSnapshot().confirmingCancellation, intent.id);
  controller.dismissCancellation();
  await controller.confirmCancellation(() => {});
  controller.setAccess({ ...access, detail: async () => ok({ ...enrollment, cancellation_allowed: false }) });
  await settle();
  controller.requestCancellation();
  assert.equal(controller.getSnapshot().confirmingCancellation, undefined);
  assert.equal(canRequestCancellation(controller.getSnapshot()), false);
});

test('duplicate taps send one cancellation, leave the held place until response, and refresh both views', async () => {
  const response = defer();
  let submissions = 0, discovery = 0;
  let current = enrollment;
  const { controller } = await openCancellation({ detail: async () => ok(current), list: async () => ok([current]),
    cancel: async id => { assert.equal(id, intent.id); submissions++; return response.promise; } });
  controller.requestCancellation();
  const first = controller.confirmCancellation(() => { discovery++; });
  controller.requestCancellation();
  await controller.confirmCancellation(() => { discovery++; });
  assert.equal(submissions, 1);
  assert.equal(controller.getSnapshot().rows[0], enrollment);
  current = cancelledEnrollment;
  response.resolve(ok(current));
  await first;
  await settle();
  assert.equal(controller.getSnapshot().rows[0], cancelledEnrollment);
  assert.match(enrollmentStatus(cancelledEnrollment).notice, /No charge/);
  assert.equal(discovery, 1);
  controller.open();
  await settle();
  assert.deepEqual(controller.getSnapshot().rows, [cancelledEnrollment]);
});

test('an accepted paid cancellation remains Confirmed and polls its outstanding refund only in foreground', async () => {
  let current = enrollment;
  const { controller, timers } = await openCancellation({ detail: async () => ok(current),
    cancel: async () => ok(current = pendingRefund) });
  controller.requestCancellation();
  await controller.confirmCancellation(() => {});
  await settle();
  assert.equal(controller.getSnapshot().rows[0].activity.confirmation_status, 'confirmed');
  assert.equal(enrollmentStatus(pendingRefund).adjustmentText, 'Refund: Requested');
  assert.equal(timers.size, 1);
  controller.setVisibility(true, false);
  assert.equal(timers.size, 0);
  controller.setVisibility(true, true);
  await settle();
  current = completedRefund;
  tick(timers);
  await settle();
  assert.equal(enrollmentStatus(controller.getSnapshot().rows[0]).payment, 'Refunded');
  assert.equal(timers.size, 0);
});

for (const reason of ['CANCELLATION_DEADLINE_PASSED', 'ACTIVITY_PAYMENT_PROCESSING', 'ENROLLMENT_NOT_CANCELLABLE']) {
  test(`stale cancellation rejection ${reason} refreshes eligibility`, async () => {
    let current = enrollment;
    const { controller } = await openCancellation({ detail: async () => ok(current),
      cancel: async () => {
        current = { ...enrollment, cancellation_allowed: false };
        return failed(reason);
      } });
    controller.requestCancellation();
    await controller.confirmCancellation(() => {});
    await settle();
    assert.equal(canRequestCancellation(controller.getSnapshot()), false);
    assert.ok(controller.getSnapshot().cancellationFeedback.text);
    assert.equal(controller.getSnapshot().rows[0], current);
  });
}

test('lost committed response recovers the refund through GET without a second POST', async () => {
  let current = enrollment, submissions = 0;
  const { controller } = await openCancellation({ detail: async () => ok(current), cancel: async () => {
    submissions++;
    current = pendingRefund;
    return failed('TEMPORARILY_UNAVAILABLE');
  } });
  controller.requestCancellation();
  await controller.confirmCancellation(() => {});
  await settle();
  assert.equal(controller.getSnapshot().rows[0], pendingRefund);
  assert.equal(controller.getSnapshot().cancellationFeedback, undefined);
  assert.equal(submissions, 1);
});

test('an unresolved response can be explicitly retried only for the same enrollment', async () => {
  const seen = [];
  let current = enrollment;
  const { controller } = await openCancellation({ detail: async () => ok(current), cancel: async id => {
    seen.push(id);
    return seen.length === 1 ? failed('network') : ok(current = cancelledEnrollment);
  } });
  controller.requestCancellation();
  await controller.confirmCancellation(() => {});
  await settle();
  assert.match(controller.getSnapshot().cancellationFeedback.text, /may have been accepted/);
  controller.requestCancellation();
  await controller.confirmCancellation(() => {});
  assert.deepEqual(seen, [intent.id, intent.id]);
});

test('missing enrollment removes stale details and controls after cancellation', async () => {
  let missing = false;
  const { controller } = await openCancellation({
    detail: async () => missing ? failed('ENROLLMENT_NOT_FOUND') : ok(enrollment),
    cancel: async () => { missing = true; return failed('ENROLLMENT_NOT_FOUND'); },
  });
  controller.requestCancellation();
  await controller.confirmCancellation(() => {});
  await settle();
  assert.equal(controller.getSnapshot().rows, undefined);
  assert.equal(canRequestCancellation(controller.getSnapshot()), false);
  assert.match(controller.getSnapshot().error, /could not be found/);
});

for (const change of ['navigation', 'account', 'foreground']) {
  test(`retired cancellation response cannot replace ${change} state`, async () => {
    const response = defer();
    let signal, discovery = 0;
    const another = { ...enrollment, id: uuid(8) };
    const { controller, access } = await openCancellation({
      detail: async id => ok(id === intent.id ? enrollment : another),
      cancel: async (_id, incoming) => { signal = incoming; return response.promise; },
    });
    controller.requestCancellation();
    const running = controller.confirmCancellation(() => { discovery++; });
    if (change === 'navigation') controller.open(another.id);
    if (change === 'account') controller.setAccess({ ...access, owner: other });
    if (change === 'foreground') {
      controller.setAccess(undefined, true);
      controller.setAccess(access);
    }
    response.resolve(ok(cancelledEnrollment));
    await running;
    await settle();
    assert.equal(signal.aborted, change !== 'navigation');
    assert.notEqual(controller.getSnapshot().rows?.[0], cancelledEnrollment);
    assert.equal(discovery, change === 'navigation' ? 1 : 0);
  });
}

test('enrollment client sends authenticated PUT, follows the owned GET paths, and retains server history order', async () => {
  const history = '/api/v1/me/enrollments';
  const seen = [];
  const row = { ...enrollment, id: uuid(8), ended_at: timestamp, participation_status: 'cancelled_by_activity' };
  const api = createEnrollmentApi(origin, async (url, options) => {
    seen.push([url, options]);
    if (options.method === 'PUT') return http(201, { data: enrollment }, history + '/' + intent.id);
    return http(200, { data: url.endsWith(history) ? [row, enrollment] : enrollment });
  });
  assert.deepEqual(await api.join(token, intent), ok(enrollment));
  assert.deepEqual(await api.detail(token, intent.id), ok(enrollment));
  assert.deepEqual(await api.list(token), ok([row, enrollment]));
  assert.equal(seen[0][0], `${origin}/api/v1/activities/${activity.id}/enrollments/${intent.id}`);
  assert.equal(seen[1][0], origin + history + '/' + intent.id);
  assert.equal(seen[0][1].body, JSON.stringify({ payment_method_id: method.id }));
  assert.equal(seen[0][1].headers.Authorization, `Bearer ${token}`);
  assert.equal(seen[0][1].redirect, 'error');
  assert.equal(seen[0][1].credentials, 'omit');
});

test('matching 200 is valid and malformed successes do not prove a rejection', async () => {
  for (const [response, expected] of [
    [http(200, { data: enrollment }), ok(enrollment)],
    [http(201, { data: enrollment }), failed('unexpected')],
    [http(200, { data: { ...enrollment, payment_method_id: other } }), failed('unexpected')],
    [http(200, { data: { ...enrollment, provider_reference: 'private' } }), failed('unexpected')],
  ]) {
    assert.deepEqual(await createEnrollmentApi(origin, async () => response).join(token, intent), expected);
  }
  assert.deepEqual(await createEnrollmentApi(origin, async () => { throw Error(); }).join(token, intent), failed('network'));
  assert.deepEqual(await createEnrollmentApi(origin, async () => new Promise(() => {}), 1).join(token, intent), failed('timeout'));
});

test('only approved error code and status pairs produce typed enrollments errors', async () => {
  for (const [status, code] of [
    [403, 'ROLE_FORBIDDEN'], [404, 'ACTIVITY_NOT_FOUND'], [409, 'ACTIVITY_FULL'], [409, 'ALREADY_ENROLLED'],
    [404, 'PAYMENT_METHOD_NOT_FOUND'], [409, 'ACTIVITY_PAYMENT_PROCESSING'], [409, 'ENROLLMENT_CLOSED'],
    [409, 'ACTIVITY_CANCELLED'], [409, 'ENROLLMENT_ID_CONFLICT'], [422, 'VALIDATION_ERROR'], [503, 'TEMPORARILY_UNAVAILABLE'],
  ]) {
    const api = createEnrollmentApi(origin, async () => http(status, { error: { code, message: 'Public error.' } }));
    assert.deepEqual(await api.join(token, intent), failed(code));
  }
  assert.deepEqual(await createEnrollmentApi(origin, async () => http(401)).list(token), failed('invalid-session'));
  const missing = createEnrollmentApi(origin, async () => http(404, { error: {
    code: 'ENROLLMENT_NOT_FOUND', message: 'Enrollment not found.',
  } }));
  assert.deepEqual(await missing.detail(token, intent.id), failed('ENROLLMENT_NOT_FOUND'));
  assert.deepEqual(await missing.join(token, intent), failed('unexpected'));
  assert.deepEqual(await createEnrollmentApi(origin, async () => http(409, { error: { code: 'ACTIVITY_FULL' } }))
    .join(token, intent), failed('unexpected'));
  assert.deepEqual(await createEnrollmentApi(origin, async () => assert.fail('invalid UUID was sent'))
    .join(token, { ...intent, id: uuid(7).replace('-4321-', '-1321-') }), failed('VALIDATION_ERROR'));
});

test('eligibility requires server availability, eligible confirmation and a freshly listed selected method', () => {
  assert.equal(selectedJoinMethod(activity, methods), method.id);
  assert.equal(selectedJoinMethod({ ...activity, confirmation_status: 'confirmed' }, methods), method.id);
  for (const state of ['full', 'closed', 'payment_processing', 'cancelled']) {
    assert.equal(selectedJoinMethod({ ...activity, enrollment_availability: state }, methods), undefined);
  }
  for (const view of [null, { ...methods, phase: 'loading' }, { ...methods, methods: [] }]) {
    assert.equal(selectedJoinMethod(activity, view), undefined);
  }
});

test('deliberate join saves the generated UUID before sending and blocks duplicate taps', async () => {
  const result = defer();
  const sent = [];
  const { controller, storage } = fixture({ join: async item => {
    assert.deepEqual(await storage.read(owner), [item]);
    sent.push(item);
    return result.promise;
  } }, undefined, randomUUID);
  await settle();
  const operation = controller.join(activity, methods, () => {});
  await controller.join(activity, methods, () => {});
  await settle();
  assert.equal(sent.length, 1);
  assert.equal(isEnrollmentId(sent[0].id), true);
  result.resolve(ok({ ...enrollment, id: sent[0].id }));
  assert.equal((await operation).id, sent[0].id);
  assert.deepEqual(await storage.read(owner), []);
  assert.equal(controller.getSnapshot().detailId, sent[0].id);
});

test('ambiguous outcome survives navigation and restart, a missing GET retains the intent, and PUT retries match', async () => {
  const sent = [];
  const first = fixture({ join: async item => { sent.push(item); return failed('unexpected'); } });
  await settle();
  await first.controller.join(activity, methods, () => {});
  first.controller.setVisibility(false, false);
  first.controller.setAccess(undefined);
  const next = fixture({ join: async item => { sent.push(item); return ok(enrollment); } }, first.storage);
  await settle();
  const pending = next.controller.getSnapshot().intents[0];
  await next.controller.recover(pending, false, () => {});
  assert.match(next.controller.getSnapshot().joinError.text, /may still complete/);
  assert.deepEqual(await first.storage.read(owner), [intent]);
  assert.equal(sent.length, 1);
  await next.controller.recover(pending, true, () => {});
  assert.deepEqual(sent, [intent, intent]);
  assert.deepEqual(await first.storage.read(owner), []);
});

test('uncertain retry rejection keeps the original UUID, while a known fresh rejection refreshes stale activity', async () => {
  const sent = [];
  const calls = [];
  const { controller, storage } = fixture({ join: async item => {
    sent.push(item);
    return failed(sent.length === 1 ? 'ACTIVITY_FULL' : sent.length === 2 ? 'timeout' : 'ACTIVITY_FULL');
  } }, undefined, randomUUID);
  await settle();
  await controller.join(activity, methods, () => calls.push('refresh'));
  assert.deepEqual(calls, ['refresh']);
  assert.deepEqual(await storage.read(owner), []);
  await controller.join(activity, methods, () => {});
  assert.notEqual(sent[0].id, sent[1].id);
  await controller.recover(controller.getSnapshot().intents[0], true, () => {});
  assert.deepEqual(sent[1], sent[2]);
  assert.deepEqual(await storage.read(owner), [sent[1]]);
});

test('durable storage and outstanding presentation are scoped by origin, owner and current authority', async () => {
  const secure = memory();
  const storage = createEnrollmentStorage(origin, secure);
  const { controller, access } = fixture({}, storage);
  await storage.write(owner, [intent]);
  await settle();
  controller.setAccess(access);
  await settle();
  assert.deepEqual(controller.getSnapshot().intents, [intent]);
  controller.setAccess(undefined);
  assert.equal(controller.getSnapshot().intents, undefined);
  await controller.recover(intent, true, () => assert.fail('cleared intent was submitted'));
  controller.setAccess({ ...access, owner: other });
  await settle();
  assert.deepEqual(controller.getSnapshot().intents, []);
  assert.deepEqual(await createEnrollmentStorage('https://different.example.test', secure).read(owner), []);
  assert.deepEqual(await storage.read(owner), [intent]);
});

test('changing session roles on revalidation retires the cancellation prompt and hides protected enrollments', async () => {
  const player = { id: owner, email: 'player@example.test', role: 'player', authorized_venue_id: null };
  const manager = { ...player, role: 'venue_manager', authorized_venue_id: other };
  const storage = createEnrollmentStorage(origin, memory());
  await storage.write(owner, [intent]);
  const controller = new EnrollmentController(storage, randomUUID);
  let account = player;
  const session = new SessionController({ me: async () => ok(account) }, {
    read: async () => ({ token, expiresAt: Date.now() + 60_000 }), clear: async () => {}, write: async () => {},
  }, undefined, undefined, undefined, undefined, {
    controller, api: { list: async () => ok([enrollment]), detail: async () => ok(enrollment),
      cancel: async () => assert.fail('Manager cannot cancel an enrollment') },
  });
  await session.restore();
  await settle();
  assert.deepEqual(controller.getSnapshot().intents, [intent]);
  controller.open(intent.id);
  controller.setVisibility(true, true);
  await settle();
  controller.requestCancellation();
  assert.equal(controller.getSnapshot().confirmingCancellation, intent.id);
  account = manager;
  session.foreground();
  assert.equal(controller.getSnapshot().intents, undefined);
  await settle();
  assert.equal(session.getSnapshot().account.role, 'venue_manager');
  assert.equal(controller.getSnapshot().rows, undefined);
  await controller.confirmCancellation(() => {});
  session.stop();
});

test('an expired session during cancellation clears protected state and stored credentials', async () => {
  const player = { id: owner, email: 'player@example.test', role: 'player', authorized_venue_id: null };
  const controller = new EnrollmentController(createEnrollmentStorage(origin, memory()), randomUUID);
  let cleared = false;
  const session = new SessionController({ me: async () => ok(player) }, {
    read: async () => ({ token, expiresAt: Date.now() + 60_000 }),
    clear: async () => { cleared = true; }, write: async () => {},
  }, undefined, undefined, undefined, undefined, {
    controller, api: { detail: async () => ok(enrollment), cancel: async () => failed('invalid-session') },
  });
  await session.restore();
  controller.open(intent.id);
  controller.setVisibility(true, true);
  await settle();
  controller.requestCancellation();
  await controller.confirmCancellation(() => assert.fail('Signed-out data refreshed'));
  assert.equal(cleared, true);
  assert.equal(session.getSnapshot().kind, 'unauthenticated');
  assert.equal(controller.getSnapshot().rows, undefined);
  assert.equal(controller.getSnapshot().detailId, undefined);
  session.stop();
});

test('My Games has loading, empty, retry and populated views and ignores a replaced screen response', async () => {
  const history = defer();
  let response = history.promise;
  const { controller } = fixture({ list: async () => response, detail: async () => ok(enrollment) });
  controller.setVisibility(true, true);
  assert.equal(controller.getSnapshot().loading, true);
  controller.open(intent.id);
  await settle();
  history.resolve(ok([]));
  await settle();
  assert.deepEqual(controller.getSnapshot().rows, [enrollment]);
  response = Promise.resolve(failed('network'));
  controller.open();
  await settle();
  assert.match(controller.getSnapshot().error, /refresh enrollments/);
  response = Promise.resolve(ok([]));
  await controller.refresh();
  assert.deepEqual(controller.getSnapshot().rows, []);
  response = Promise.resolve(ok([enrollment]));
  await controller.refresh();
  assert.deepEqual(controller.getSnapshot().rows, [enrollment]);
});

test('active payment polling backs off after a failure, pauses offscreen and stops for Needs Attention', async () => {
  const active = { ...enrollment, payment: { status: 'processing', adjustment: null } };
  const parked = { ...active, payment: { status: 'processing', adjustment: { kind: 'reversal', status: 'needs_attention' } } };
  let response = ok([active]);
  let requests = 0;
  const { controller, timers } = fixture({ list: async () => { requests++; return response; } });
  controller.setVisibility(true, true);
  await settle();
  assert.deepEqual([...timers.values()], [3000]);
  response = failed('network');
  tick(timers);
  await settle();
  assert.deepEqual([...timers.values()], [6000]);
  controller.setVisibility(true, false);
  assert.equal(timers.size, 0);
  assert.equal(requests, 2);
  response = ok([parked]);
  controller.setVisibility(true, true);
  await settle();
  assert.equal(requests, 3);
  assert.equal(timers.size, 0);
  await controller.refresh();
  assert.equal(requests, 4);
});

test('participation, activity, payment and adjustment stay independent for refunds and reversals', () => {
  const row = { ...enrollment, participation_status: 'cancelled_by_player', ended_at: timestamp,
    activity: { ...activity, confirmation_status: 'confirmed' },
    payment: { status: 'processing', adjustment: { kind: 'refund', status: 'needs_attention' } } };
  assert.equal(isEnrollment(row), true);
  assert.deepEqual(enrollmentStatus(row), {
    participation: 'Cancelled by player', payment: 'Processing', adjustmentText: 'Refund: Needs attention',
    notice: 'The adjustment is still outstanding. Refresh to check its status.',
  });
  assert.equal(row.activity.confirmation_status, 'confirmed');
  assert.equal(shouldPoll(row), false);
  assert.equal(isEnrollment({ ...row, payment: { ...row.payment, status: 'refunded' } }), false);
  assert.equal(isEnrollment({ ...row, payment: { status: 'refunded', adjustment: { kind: 'refund', status: 'succeeded' } } }), true);
  const screen = readFileSync(new URL('../src/PlayerEnrollments.tsx', import.meta.url), 'utf8');
  assert.match(screen, /Simulated payment/);
  assert.match(screen, /Cancelling releases your place/);
  const reversal = { ...row, participation_status: 'cancelled_by_activity', cancellation_allowed: false,
    payment: { status: 'processing', adjustment: { kind: 'reversal', status: 'resolving' } } };
  assert.equal(enrollmentStatus(reversal).adjustmentText, 'Reversal: Resolving');
  assert.equal(shouldPoll(reversal), true);
  assert.equal(enrollmentStatus({ ...reversal, payment: {
    status: 'reversed', adjustment: { kind: 'reversal', status: 'succeeded' },
  } }).payment, 'Reversed');
});

test('payment collection notice uses singular and plural thresholds and immediate collection for confirmed activities', () => {
  assert.equal(collectionNotice({ ...activity, minimum_participants: 1 }),
    'Payment collection starts when 1 player holds a place.');
  assert.equal(collectionNotice(activity), 'Payment collection starts when 2 players hold places.');
  assert.equal(collectionNotice({ ...activity, confirmation_status: 'confirmed' }),
    'Payment collection starts immediately after acceptance.');
});
