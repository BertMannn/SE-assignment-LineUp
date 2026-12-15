import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { test } from 'node:test';
import { createPublicationApi, publicationFields, timestampFields } from '../src/publicationApi.ts';
import { copenhagenOptions, emptyPublicationEditor, formatPrice, minorUnits, validateDraft } from '../src/publicationForm.ts';
import { SessionController, navigationFor } from '../src/session.ts';
import { venueActivityCard, venueMonitoringMessage } from '../src/venueMonitoring.ts';

const origin = 'https://lineup.example.test:8445';
const token = 'test.header.signature';
const venue = { id: '00000000-0000-0000-0000-000000000001', name: 'Harbor', location: 'Odense' };
const court = { id: '00000000-0000-0000-0000-000000000002', label: 'Hall A', kind: 'court' };
const account = { id: '00000000-0000-0000-0000-000000000003', email: 'manager@example.test',
  role: 'venue_manager', authorized_venue_id: venue.id };
const otherVenue = { ...venue, id: '00000000-0000-0000-0000-000000000004', name: 'Meadow' };
const facilities = { venue, courts: [court], supported_sports: ['football'] };
const draft = {
  court_id: court.id, sport: 'badminton', minimum_participants: '4', maximum_participants: '8', price_minor: '50.00',
  starts_at: { date: '2026-12-12', time: '23:30' }, ends_at: { date: '2026-12-13', time: '00:30' },
  enrollment_deadline_at: { date: '2026-12-11', time: '16:00' },
  cancellation_deadline_at: { date: '2026-12-12', time: '23:30' },
};
const { input } = validateDraft(draft, [court]);
const activity = {
  id: '00000000-0000-0000-0000-000000000005', sport: input.sport, court, venue,
  ...Object.fromEntries(timestampFields.map(field => [field, new Date(input[field]).toISOString()])),
  minimum_participants: 4, maximum_participants: 8, price_minor: 5000,
  participant_count: 0, remaining_capacity: 8, currency: 'DKK', confirmation_status: 'pending',
  enrollment_availability: 'available',
};
const response = (status, data, extra = {}) => ({ status, async json() { return data; }, ...extra });
const error = (code, fields) => ({ error: { code, message: 'untrusted server detail', fields } });
const ok = data => ({ ok: true, data });
const rejected = reason => ({ ok: false, reason });

test('DKK conversion is exact for zero, ordinary decimals, decimal comma and safe integer boundary', () => {
  for (const [amount, expected] of [['0', 0], ['50', 5000], ['50.00', 5000], ['12.34', 1234],
    ['12,34', 1234], ['90071992547409.91', Number.MAX_SAFE_INTEGER]]) {
    assert.equal(minorUnits(amount), expected);
  }
  assert.equal(formatPrice(Number.MAX_SAFE_INTEGER), '90071992547409.91 DKK');
  for (const invalid of ['', '-1', '+1', '9.001', '1e3', '.1', '12.', '1,234.50', '90071992547409.92']) {
    assert.equal(minorUnits(invalid), undefined);
  }
});

test('Copenhagen options match winter and summer and reject the spring gap and malformed dates', () => {
  assert.equal(copenhagenOptions('2026-01-15', '12:00').choices[0].timestamp, '2026-01-15T12:00:00+01:00');
  assert.equal(copenhagenOptions('2026-07-15', '12:00').choices[0].timestamp, '2026-07-15T12:00:00+02:00');
  assert.deepEqual(copenhagenOptions('2026-03-29', '02:30').choices, []);
  for (const [date, time] of [['2026-02-29', '12:30'], ['2026-03-29', '24:00'], ['2026-3-29', '02:30']]) {
    assert.equal(copenhagenOptions(date, time).kind, 'invalid');
  }
});

test('repeated hour requires and preserves an explicit occurrence and duration uses instants', () => {
  const wall = { date: '2026-10-25', time: '02:30' };
  const choices = copenhagenOptions(wall.date, wall.time).choices;
  assert.deepEqual(choices.map(choice => choice.offset), ['+02:00', '+01:00']);
  assert.equal(choices[1].instant - choices[0].instant, 3600000);
  const earlier = { date: '2026-10-24', time: '12:00' };
  const example = { ...draft, starts_at: wall, ends_at: { ...wall, offset: '+01:00' },
    enrollment_deadline_at: earlier, cancellation_deadline_at: earlier };
  assert.match(validateDraft(example, [court]).errors.starts_at, /occurrence/);
  const result = validateDraft({ ...example, starts_at: { ...wall, offset: '+02:00' } }, [court]);
  assert.equal(result.ok, true);
  assert.equal(result.input.starts_at, '2026-10-25T02:30:00+02:00');
  assert.equal(result.input.ends_at, '2026-10-25T02:30:00+01:00');
  assert.match(validateDraft({ ...example, starts_at: { ...wall, offset: '+01:00' } }, [court]).errors.ends_at, /after/);
});

test('device time zone does not change Copenhagen conversion', () => {
  const moduleUrl = new URL('../src/publicationForm.ts', import.meta.url).href;
  const outputs = ['America/Los_Angeles', 'Asia/Tokyo'].map(TZ => execFileSync(process.execPath,
    ['--experimental-default-type=module', '--input-type=module', '-e', `import {copenhagenOptions} from ${JSON.stringify(moduleUrl)};
      console.log(copenhagenOptions('2026-10-25', '02:30').choices.map(c => c.timestamp).join(','));`],
    { env: { ...process.env, TZ }, encoding: 'utf8' }).trim());
  assert.deepEqual(outputs, Array(2).fill('2026-10-25T02:30:00+02:00,2026-10-25T02:30:00+01:00'));
});

test('cross-midnight and independent deadline ordering work, including equality and past times', () => {
  assert.equal(Date.parse(input.ends_at) - Date.parse(input.starts_at), 3600000);
  assert.equal(input.cancellation_deadline_at, input.starts_at);
  const reversedDeadlines = { ...draft, enrollment_deadline_at: draft.starts_at, cancellation_deadline_at: draft.enrollment_deadline_at };
  assert.ok(validateDraft(reversedDeadlines, [court]).ok);
  for (const field of ['enrollment_deadline_at', 'cancellation_deadline_at']) {
    assert.match(validateDraft({ ...draft, [field]: draft.ends_at }, [court]).errors[field], /at or before/);
  }
  assert.match(validateDraft({ ...draft, ends_at: draft.starts_at }, [court]).errors.ends_at, /after/);
  assert.ok(validateDraft({ ...draft, ...Object.fromEntries(timestampFields.map(field =>
    [field, { ...draft[field], date: draft[field].date.replace('2026', '2000') }])) }, [court]).ok);
});

test('form validates sport, venue court and PostgreSQL integer boundaries', () => {
  for (const value of ['0', '1.0', '1e1', '2147483648', 'true', '']) {
    assert.ok(validateDraft({ ...draft, minimum_participants: value }, [court]).errors.minimum_participants);
  }
  assert.ok(validateDraft({ ...draft, minimum_participants: '2147483647', maximum_participants: '2147483647' }, [court]).ok);
  assert.ok(validateDraft({ ...draft, maximum_participants: '3' }, [court]).errors.maximum_participants);
  assert.ok(validateDraft({ ...draft, sport: 'Badminton' }, [court]).errors.sport);
  assert.ok(validateDraft(draft, []).errors.court_id);
});

test('HTTPS, exact fixed paths, omitted cookies, and exact publication payload', async () => {
  const calls = [];
  const api = createPublicationApi(origin, async (url, options) => {
    calls.push({ url, options });
    return options.method === 'GET' ? response(200, { data: facilities }) : response(201, { data: activity });
  });
  assert.deepEqual(await api.venue(token), ok(facilities));
  assert.deepEqual(await api.publish(token, { ...input, venue_id: venue.id, id: activity.id }, venue.id), ok(activity));
  assert.deepEqual(calls.map(call => call.url), [origin + '/api/v1/me/venue', origin + '/api/v1/activities']);
  for (const { options } of calls) {
    assert.equal(options.headers.Authorization, `Bearer ${token}`);
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
  }
  const parsed = JSON.parse(calls[1].options.body);
  assert.deepEqual(Object.keys(parsed), publicationFields);
  assert.deepEqual(parsed, input);
  assert.ok(!JSON.stringify(parsed).includes(token));
  const invalid = createPublicationApi('http://lineup.example.test', () => assert.fail('invalid origin reached fetch'));
  assert.deepEqual(await invalid.venue(token), rejected('configuration'));
  await api.venue('invalid-token\n');
  assert.equal(calls.length, 2);
});

test('venue data rejects unsupported kinds, duplicates and extra fields', async () => {
  for (const invalid of [{ ...facilities, courts: [court, court] }, { ...facilities, courts: [{ ...court, kind: 'room' }] },
    { ...facilities, venue: { ...venue, assigned_by: account.id } }, { ...facilities, supported_sports: [42] }]) {
    const api = createPublicationApi(origin, async () => response(200, { data: invalid }));
    assert.deepEqual(await api.venue(token), rejected('unexpected'));
  }
});

test('POST accepts Pending with Closed and rejects malformed or unrelated successful responses as uncertain', async () => {
  const closed = { ...activity, enrollment_availability: 'closed' };
  const makeApi = data => createPublicationApi(origin, async () => response(201, { data }));
  assert.deepEqual(await makeApi(closed).publish(token, input, venue.id), ok(closed));
  for (const invalid of [{ ...activity, venue: otherVenue }, { ...activity, participant_count: 1 },
    { ...activity, confirmation_status: 'confirmed' }, { ...activity, starts_at: input.starts_at },
    { ...activity, price_minor: '5000' }, { ...activity, token }, { ...activity, enrollment_availability: 'full' }]) {
    assert.deepEqual(await makeApi(invalid).publish(token, input, venue.id), rejected('uncertain'));
  }
});

test('POST distinguishes approved status codes and exposes only safe validation field names', async () => {
  const cases = [[409, 'COURT_TIME_CONFLICT', 'court-conflict'], [404, 'COURT_NOT_FOUND', 'court-not-found'],
    [403, 'ROLE_FORBIDDEN', 'role-forbidden'], [403, 'VENUE_ACCESS_DENIED', 'venue-unavailable'],
    [503, 'TEMPORARILY_UNAVAILABLE', 'unavailable'], [401, 'INVALID_TOKEN', 'invalid-session']];
  for (const [status, code, reason] of cases) {
    const api = createPublicationApi(origin, async () => response(status, error(code)));
    assert.deepEqual(await api.publish(token, input, venue.id), rejected(reason));
  }
  const validation = createPublicationApi(origin, async () => response(422, error('VALIDATION_ERROR',
    { price_minor: 'text from server', starts_at: token, token: 'ignored' })));
  assert.deepEqual(await validation.publish(token, input, venue.id),
    { ok: false, reason: 'validation', fields: ['starts_at', 'price_minor'] });
});

test('each uncertain POST, including redirects, timeouts and body errors, is sent once', async () => {
  for (const transport of [async () => response(302, {}), async () => response(201, { data: activity },
    { url: 'https://other.example.test/api/v1/activities' }), async () => response(201, {}, { redirected: true }),
    async () => { throw new Error(token); }, async () => response(201, {}, { json: () => new Promise(() => {}) }),
    async () => response(409, { error: { code: 'COURT_TIME_CONFLICT' } })]) {
    let calls = 0;
    const api = createPublicationApi(origin, async (...args) => { calls++; return transport(...args); }, 10);
    assert.deepEqual(await api.publish(token, input, venue.id), rejected('uncertain'));
    assert.equal(calls, 1);
  }
});

function deferred() {
  let resolve;
  const promise = new Promise(settle => { resolve = settle; });
  return { promise, resolve };
}

function session(publicationApi, initialAccount = account) {
  let current = initialAccount;
  let stored = { token, expiresAt: 300000 };
  let verify = async () => ok(current);
  const observed = [];
  const controller = new SessionController({ me: () => verify(),
    login: async () => ok({ access_token: token, expires_in: 3600, account: current }) }, {
    async read() { return stored; }, async clear() { stored = null; }, async write(value) { stored = value; },
  }, { now: () => 0, schedule: () => () => {} }, publicationApi);
  controller.subscribe(() => observed.push(controller.getSnapshot()));
  return { controller, observed, setAccount: value => { current = value; }, setVerify: value => { verify = value; },
    stored: () => stored };
}

const reviewing = { phase: 'review', draft, review: input, errors: {} };

test('venue monitoring validates the public response and represents loading, empty and refreshed results', async () => {
  const calls = [];
  const replies = [response(200, { data: [] }), response(503, error('TEMPORARILY_UNAVAILABLE')),
    response(200, { data: [activity] }), response(200, { data: [{ ...activity, provider_reference: 'private' }] })];
  const api = createPublicationApi(origin, async (url, options) => {
    calls.push({ url, options });
    return replies.shift();
  });
  const load = () => api.activities(token, new AbortController().signal);
  assert.match(venueMonitoringMessage(), /Loading/);
  assert.match(venueMonitoringMessage(await load()), /no published activities/);
  assert.match(venueMonitoringMessage(await load()), /temporarily unavailable/);
  assert.deepEqual(await load(), ok([activity]));
  assert.deepEqual(await load(), rejected('unexpected'));
  assert.equal(calls.length, 4);
  assert.ok(calls.every(({ url, options }) => url === origin + '/api/v1/me/venue/activities' &&
    options.method === 'GET' && options.headers.Authorization === `Bearer ${token}`));
});

test('venue activity cards show Copenhagen schedule and distinct capacity, confirmation and availability', () => {
  for (const [confirmation_status, enrollment_availability, confirmation, availability] of [
    ['pending', 'available', 'Pending', 'Available'],
    ['confirmed', 'full', 'Confirmed', 'Full'],
    ['confirmed', 'closed', 'Confirmed', 'Closed'],
    ['payment_processing', 'payment_processing', 'Payment processing', 'Payment processing'],
    ['cancelled', 'cancelled', 'Cancelled', 'Cancelled'],
  ]) {
    const card = venueActivityCard({
      ...activity, confirmation_status, enrollment_availability, participant_count: 8, remaining_capacity: 0,
    });
    assert.equal(card.confirmation, confirmation);
    assert.equal(card.availability, availability);
    assert.equal(card.participants, '8 / 8');
    assert.equal(card.minimum, 4);
    assert.match(card.start, /^2026-12-12 23:30/);
    assert.match(card.end, /^2026-12-13 00:30/);
  }
});

test('manager monitoring ignores stale refreshes and accounts without disturbing an active publication editor', async () => {
  const pending = [];
  const feature = session({
    venue: async () => ok(facilities),
    activities: () => { const task = deferred(); pending.push(task); return task.promise; },
  });
  const { controller } = feature;
  const request = () => new AbortController();
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  const old = request();
  const stale = controller.loadVenueActivities(old.signal);
  old.abort();
  const fresh = controller.loadVenueActivities(request().signal);
  pending[1].resolve(ok([activity]));
  pending[0].resolve(ok([]));
  assert.deepEqual(await stale, rejected('cancelled'));
  assert.deepEqual(await fresh, ok([activity]));
  assert.deepEqual(controller.getPublicationEditor(), reviewing);
  const previous = controller.loadVenueActivities(request().signal);
  feature.setAccount({ ...account, id: otherVenue.id, role: 'player', authorized_venue_id: null });
  await controller.restore();
  pending[2].resolve(ok([activity]));
  assert.deepEqual(await previous, rejected('cancelled'));
  assert.deepEqual(await controller.loadVenueActivities(request().signal), rejected('role-forbidden'));
  assert.equal(pending.length, 3);
});

test('manager monitoring rejects a changed venue and discards requests superseded by sign-out', async () => {
  const pending = [];
  const reassignedActivity = { ...activity, venue: otherVenue };
  const feature = session({
    activities: () => { const task = deferred(); pending.push(task); return task.promise; },
  });
  const { controller } = feature;
  const load = () => controller.loadVenueActivities(new AbortController().signal);
  await controller.restore();
  const staleAssignment = load();
  feature.setAccount({ ...account, authorized_venue_id: otherVenue.id });
  pending[0].resolve(ok([reassignedActivity]));
  assert.deepEqual(await staleAssignment, rejected('assignment-changed'));
  assert.equal(controller.getSnapshot().account.authorized_venue_id, otherVenue.id);
  const revalidated = load();
  pending[1].resolve(ok([reassignedActivity]));
  assert.deepEqual(await revalidated, ok([reassignedActivity]));
  const beforeSignOut = load();
  await controller.logout();
  pending[2].resolve(ok([reassignedActivity]));
  assert.deepEqual(await beforeSignOut, rejected('cancelled'));
  assert.deepEqual(await load(), rejected('role-forbidden'));
});

function enterEditor(controller, view = reviewing) {
  controller.changePublicationEditor(controller.getSnapshot(), () => view);
}

test('session gates publication on an authorized court and synchronously suppresses duplicate taps', async () => {
  const pending = deferred();
  let calls = 0;
  const { controller, observed } = session({ venue: async () => ok(facilities), publish: () => { calls++; return pending.promise; } });
  await controller.restore();
  assert.deepEqual(await controller.publishActivity(input), rejected('court-not-found'));
  await controller.loadVenue();
  assert.deepEqual(await controller.publishActivity({ ...input, court_id: activity.id }), rejected('court-not-found'));
  const first = controller.publishActivity(input);
  assert.deepEqual(await controller.publishActivity(input), rejected('busy'));
  pending.resolve(ok(activity));
  assert.deepEqual(await first, ok(activity));
  assert.equal(calls, 1);
  assert.ok(!JSON.stringify(observed).includes(token));
});

test('recoverable conflict preserves reviewed values and revoked court clears the editor', async () => {
  let currentFacilities = facilities;
  const { controller } = session({ venue: async () => ok(currentFacilities), publish: async () => rejected('court-conflict') });
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  assert.deepEqual(await controller.publishActivity(input), rejected('court-conflict'));
  await controller.restore();
  await controller.loadVenue();
  const editor = controller.getPublicationEditor();
  assert.equal(editor.phase, 'form');
  assert.equal(editor.feedback, 'This court already has an activity in that time slot.');
  assert.deepEqual(validateDraft(editor.draft, [court]).input, input);
  currentFacilities = { ...facilities, courts: [] };
  await controller.loadVenue();
  assert.deepEqual(await controller.publishActivity(input), rejected('court-not-found'));
  assert.deepEqual(controller.getPublicationEditor(), emptyPublicationEditor());
});

test('publication 401 removes the saved session and manager authorization', async () => {
  const { controller, stored } = session({ venue: async () => ok(facilities), publish: async () => rejected('invalid-session') });
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  assert.deepEqual(await controller.publishActivity(input), rejected('invalid-session'));
  assert.equal(stored(), null);
  assert.equal(navigationFor(controller.getSnapshot()), null);
  assert.equal(controller.getPublicationEditor(), undefined);
});

test('403 rechecks the role, and changed venue reads never expose facilities to the previous account snapshot', async () => {
  const first = session({ venue: async () => ok(facilities), publish: async () => rejected('role-forbidden') });
  await first.controller.restore();
  await first.controller.loadVenue();
  first.setAccount({ ...account, role: 'player', authorized_venue_id: null });
  await first.controller.publishActivity(input);
  assert.equal(navigationFor(first.controller.getSnapshot()), 'player');
  assert.deepEqual(await first.controller.loadVenue(), rejected('role-forbidden'));
  const second = session({ venue: async () => ok({ ...facilities, venue: otherVenue }) });
  await second.controller.restore();
  second.setAccount({ ...account, authorized_venue_id: otherVenue.id });
  assert.deepEqual(await second.controller.loadVenue(), rejected('assignment-changed'));
  assert.equal(second.controller.getSnapshot().account.authorized_venue_id, otherVenue.id);
  assert.equal((await second.controller.loadVenue()).data.venue.id, otherVenue.id);
});

test('late responses after logout or foreground replacement cannot reveal venue or publication data', async () => {
  const firstRead = deferred();
  const first = session({ venue: () => firstRead.promise });
  await first.controller.restore();
  const loading = first.controller.loadVenue();
  await first.controller.logout();
  firstRead.resolve(ok(facilities));
  assert.deepEqual(await loading, rejected('cancelled'));
  const posting = deferred();
  const second = session({ venue: async () => ok(facilities), publish: () => posting.promise });
  await second.controller.restore();
  await second.controller.loadVenue();
  const old = second.controller.publishActivity(input);
  second.setAccount({ ...account, id: activity.id, authorized_venue_id: otherVenue.id });
  await second.controller.restore();
  posting.resolve(ok(activity));
  assert.deepEqual(await old, rejected('cancelled'));
  assert.equal(second.controller.hasUncertainPublication(), false);
});

test('uncertain publication stays blocked through session refresh until a deliberate check', async () => {
  let calls = 0;
  const pending = deferred();
  const { controller } = session({ venue: async () => ok(facilities), publish: () => { calls++; return pending.promise; } });
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  const first = controller.publishActivity(input);
  await controller.restore();
  pending.resolve(rejected('uncertain'));
  assert.deepEqual(await first, rejected('cancelled'));
  assert.equal(controller.hasUncertainPublication(), false);
  await controller.loadVenue();
  assert.equal(controller.hasUncertainPublication(), true);
  assert.deepEqual(controller.getPublicationEditor(), { ...reviewing, phase: 'form', review: undefined });
  assert.deepEqual(await controller.publishActivity(input), rejected('uncertain'));
  assert.equal(calls, 1);
  controller.acknowledgePublicationCheck(controller.getSnapshot());
  assert.equal(controller.hasUncertainPublication(), false);
});

test('a publication 503 is reported as unavailable and blocks replay until a deliberate check', async () => {
  let calls = 0;
  const { controller } = session({ venue: async () => ok(facilities), publish: async () => {
    calls++;
    return rejected('unavailable');
  } });
  await controller.restore();
  await controller.loadVenue();
  assert.deepEqual(await controller.publishActivity(input), rejected('unavailable'));
  assert.equal(controller.hasUncertainPublication(), true);
  assert.deepEqual(await controller.publishActivity(input), rejected('uncertain'));
  assert.equal(calls, 1);
});

test('a committed receipt survives same-authority foreground revalidation and is cleared by logout', async () => {
  const { controller } = session({ venue: async () => ok(facilities), publish: async () => ok(activity) });
  await controller.restore();
  await controller.loadVenue();
  await controller.publishActivity(input);
  const revalidating = controller.restore();
  assert.equal(controller.publicationReceipt(), undefined);
  await revalidating;
  assert.equal(controller.publicationReceipt(), undefined);
  await controller.loadVenue();
  assert.deepEqual(controller.publicationReceipt(), activity);
  await controller.logout();
  assert.equal(controller.publicationReceipt(), undefined);
});

test('foreground revalidation restores only a verified same-manager draft, validation feedback and review', async () => {
  let response = Promise.resolve(ok(facilities));
  let posts = 0;
  const { controller, setVerify } = session({ venue: () => response, publish: async () => { posts++; return ok(activity); } });
  await controller.restore();
  await controller.loadVenue();
  const form = { phase: 'form', draft, errors: { maximum_participants: 'Check the limit.' }, feedback: 'Check the form.' };
  enterEditor(controller, form);
  const accountCheck = deferred();
  setVerify(() => accountCheck.promise);
  const authenticated = deferred();
  const unsubscribe = controller.subscribe(() => {
    if (controller.getSnapshot().kind === 'authenticated') authenticated.resolve();
  });
  controller.foreground();
  assert.equal(controller.getSnapshot().kind, 'restoring');
  assert.equal(controller.getPublicationEditor(), undefined);
  accountCheck.resolve(ok(account));
  await authenticated.promise;
  unsubscribe();
  assert.equal(controller.getPublicationEditor(), undefined);
  assert.equal(controller.getPublicationFacilities(), undefined);
  const venueCheck = deferred();
  response = venueCheck.promise;
  const loading = controller.loadVenue();
  assert.equal(controller.getPublicationEditor(), undefined);
  venueCheck.resolve(ok(facilities));
  await loading;
  assert.deepEqual(controller.getPublicationEditor(), form);
  enterEditor(controller);
  await controller.restore();
  await controller.loadVenue();
  assert.deepEqual(controller.getPublicationEditor(), reviewing);
  assert.equal(posts, 0);
});

test('failed account and venue revalidation hide held drafts until both checks succeed', async () => {
  let venueResult = ok(facilities);
  const { controller, setVerify } = session({ venue: async () => venueResult });
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  setVerify(async () => rejected('network'));
  await controller.restore();
  assert.equal(controller.getSnapshot().kind, 'restore-error');
  assert.equal(controller.getPublicationEditor(), undefined);
  setVerify(async () => ok(account));
  await controller.restore();
  venueResult = rejected('timeout');
  await controller.loadVenue();
  assert.equal(controller.getPublicationEditor(), undefined);
  venueResult = ok(facilities);
  await controller.loadVenue();
  assert.deepEqual(controller.getPublicationEditor(), reviewing);
});

test('account, role, venue and court changes discard the previous manager form and review', async () => {
  for (const [changedAccount, changedFacilities] of [
    [{ ...account, id: activity.id }, facilities],
    [{ ...account, role: 'player', authorized_venue_id: null }, facilities],
    [{ ...account, authorized_venue_id: otherVenue.id }, { ...facilities, venue: otherVenue }],
    [account, { ...facilities, courts: [] }],
  ]) {
    let venueResult = facilities;
    const { controller, setAccount } = session({ venue: async () => ok(venueResult) });
    await controller.restore();
    await controller.loadVenue();
    enterEditor(controller);
    const previousSession = controller.getSnapshot();
    setAccount(changedAccount);
    venueResult = changedFacilities;
    await controller.restore();
    await controller.loadVenue();
    controller.changePublicationEditor(previousSession, () => reviewing);
    if (changedAccount.role === 'player') assert.equal(controller.getPublicationEditor(), undefined);
    else assert.deepEqual(controller.getPublicationEditor(), emptyPublicationEditor());
    setAccount(account);
    venueResult = facilities;
    await controller.restore();
    await controller.loadVenue();
    assert.deepEqual(controller.getPublicationEditor(), emptyPublicationEditor());
  }
});

test('sign-out clears the editor and an old venue response cannot fill a new login session', async () => {
  const oldVenue = deferred();
  let result = Promise.resolve(ok(facilities));
  const { controller, setAccount } = session({ venue: () => result });
  await controller.restore();
  await controller.loadVenue();
  enterEditor(controller);
  const previousSession = controller.getSnapshot();
  result = oldVenue.promise;
  const loading = controller.loadVenue();
  await controller.logout();
  assert.equal(controller.getPublicationEditor(), undefined);
  setAccount({ ...account, id: activity.id, authorized_venue_id: otherVenue.id });
  result = Promise.resolve(ok({ ...facilities, venue: otherVenue }));
  assert.ok(await controller.submit('login', { email: 'manager@example.test', password: 'synthetic input' }));
  await controller.loadVenue();
  oldVenue.resolve(ok(facilities));
  assert.deepEqual(await loading, rejected('cancelled'));
  controller.changePublicationEditor(previousSession, () => reviewing);
  assert.deepEqual(controller.getPublicationEditor(), emptyPublicationEditor());
  assert.equal(controller.getPublicationFacilities().venue.id, otherVenue.id);
});
