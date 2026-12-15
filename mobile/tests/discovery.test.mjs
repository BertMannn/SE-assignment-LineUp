import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { test } from 'node:test';
import { createDiscoveryApi } from '../src/discoveryApi.ts';
import { discoveryCard, discoveryDetails, discoveryEmptyMessage, discoveryMessages, fullCapacityRow } from '../src/discoveryPresentation.ts';
import { SessionController, navigationFor } from '../src/session.ts';

const origin = 'https://lineup.example.test:8446';
const token = 'fixture.access.token';
const path = '/api/v1/activities';
const id = '45ff9cb2-37e8-47d3-bc17-c5eea0a9ef16';
const secondId = 'c2f78f0e-dcff-436e-a9a8-c83083347b57';
const player = { id, email: 'player@example.test', role: 'player', authorized_venue_id: null };
const manager = { ...player, role: 'venue_manager', authorized_venue_id: secondId };

function activity(changes = {}) {
  return {
    id, sport: 'badminton', venue: { id, name: 'Harbor Sports Hall', location: 'Odense' },
    court: { id: secondId, label: 'Hall A', kind: 'court' },
    starts_at: '2099-01-15T17:00:00Z', ends_at: '2099-01-15T18:00:00Z',
    enrollment_deadline_at: '2099-01-15T15:00:00Z', cancellation_deadline_at: '2099-01-15T14:00:00Z',
    minimum_participants: 4, maximum_participants: 8, participant_count: 2, remaining_capacity: 6,
    price_minor: 5050, currency: 'DKK', confirmation_status: 'pending', enrollment_availability: 'available',
    ...changes,
  };
}

const ok = data => ({ ok: true, data });
const failed = reason => ({ ok: false, reason });
const http = (status, data, extras = {}) => ({ status, async json() { return data; }, ...extras });
const settle = () => new Promise(resolve => setImmediate(resolve));

test('discovery sends exact authorized HTTPS GETs for the list, filter and canonical detail UUID', async () => {
  const calls = [];
  const api = createDiscoveryApi(origin, async (url, options) => {
    calls.push({ url, options });
    if (url.endsWith(id)) return http(200, { data: activity() }, { url });
    const data = url.includes('?sport=') ? [activity({ sport: 'table-tennis' })] : [
      activity({ id: secondId, confirmation_status: 'confirmed' }), activity(),
    ];
    return http(200, { data }, { url });
  });
  const list = await api.list(token);
  assert.deepEqual(list.data.map(row => row.id), [secondId, id]);
  assert.equal((await api.list(token, { sport: 'table-tennis' })).data[0].sport, 'table-tennis');
  assert.deepEqual(await api.detail(token, id), ok(activity()));
  assert.deepEqual(calls.map(call => call.url), [origin + path, `${origin}${path}?sport=table-tennis`, `${origin}${path}/${id}`]);
  for (const { options } of calls) {
    assert.equal(options.method, 'GET');
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.body, undefined);
    assert.deepEqual(options.headers, { Accept: 'application/json', Authorization: 'Bearer fixture.access.token' });
  }
});

test('unsafe origins, credentials, query values and identifiers never reach the transport', async () => {
  let requests = 0;
  const fetch = async () => { requests++; return http(200, { data: [] }); };
  const api = createDiscoveryApi(origin, fetch);
  assert.deepEqual(await createDiscoveryApi('http://lineup.example.test', fetch).list(token), failed('configuration'));
  assert.deepEqual(await api.list('unsafe token'), failed('unexpected'));
  for (const filter of ['', 'badminton&sport=tennis', 'table tennis', 'badminton\n', 'badminton%26tennis']) {
    assert.deepEqual(await api.list(token, { sport: filter }), failed('validation'));
  }
  for (const key of [`${id}/..`, `${id}?sport=tennis`, `${id}%2F..`, id.toUpperCase()]) {
    assert.deepEqual(await api.detail(token, key), failed('validation'));
  }
  assert.equal(requests, 0);
});

test('location and Copenhagen date are encoded singly or combined with sport', async () => {
  const calls = [];
  const api = createDiscoveryApi(origin, async url => {
    calls.push(url);
    return http(200, { data: [] });
  });
  const location = 'Åby & #_%';
  const date = '2028-02-29';
  for (const filters of [
    { location }, { date }, { sport: 'badminton', location, date }, { location: ' Odense ' }, { location: '\ufeff' },
  ]) {
    assert.deepEqual(await api.list(token, filters), ok([]));
    assert.deepEqual(Object.fromEntries(new URL(calls.at(-1)).searchParams), filters);
  }
  for (const filters of [
    { location: '' }, { location: '  ' }, { location: '\u0085\u00a0' }, { location: 'Odense\0' }, { date: '2099-02-29' },
    { date: '2099-01-15T00:00:00Z' }, { date: '2099-1-15' }, { date: '0000-01-01' },
  ]) {
    assert.deepEqual(await api.list(token, filters), failed('validation'));
  }
  assert.equal(calls.length, 5);
});

test('empty arrays are valid for either filter and activity or envelope mismatches are rejected', async () => {
  let payload = { data: [] };
  const api = createDiscoveryApi(origin, async () => http(200, payload));
  assert.deepEqual(await api.list(token), ok([]));
  assert.deepEqual(await api.list(token, { sport: 'football' }), ok([]));
  assert.deepEqual(await api.detail(token, id), failed('unexpected'));
  for (const wrong of [
    {}, { data: [], count: 0 }, { data: activity() }, { data: [activity(), activity()] },
    { data: [activity({ enrollment_availability: 'full' })] },
    { data: [activity({ provider_reference: 'fixture-private' })] },
    { data: [activity({ starts_at: '2099-02-31T12:00:00Z' })] },
    { data: [activity({ starts_at: '2099-01-15T17:00:00+01:00' })] },
    { data: [activity({ maximum_participants: 8.5 })] },
    { data: [activity({ remaining_capacity: 5 })] },
    { data: [activity({ price_minor: Number.MAX_SAFE_INTEGER + 1 })] },
    { data: [activity({ currency: 'USD' })] },
    { data: [activity({ confirmation_status: 'available' })] },
    { data: [activity({ court: { id, label: 'Hall A', kind: 'other' } })] },
  ]) {
    payload = wrong;
    assert.deepEqual(await api.list(token), failed('unexpected'));
  }
  payload = { data: [activity()] };
  assert.deepEqual(await api.list(token, { sport: 'football' }), failed('unexpected'));
  payload = { data: activity({ id: secondId }) };
  assert.deepEqual(await api.detail(token, id), failed('unexpected'));
  const full = activity({ enrollment_availability: 'full', participant_count: 9, remaining_capacity: -1 });
  payload = { data: full };
  assert.deepEqual(await api.detail(token, id), ok(full));
});

test('discovery classifies contract errors without using raw backend messages', async () => {
  for (const [status, code, reason] of [
    [401, 'INVALID_TOKEN', 'invalid-session'], [403, 'ROLE_FORBIDDEN', 'role-forbidden'],
    [404, 'ACTIVITY_NOT_FOUND', 'not-found'], [422, 'VALIDATION_ERROR', 'validation'],
    [500, 'INTERNAL_ERROR', 'unavailable'], [503, 'TEMPORARILY_UNAVAILABLE', 'unavailable'],
    [500, 'WRONG_CODE', 'unexpected'],
  ]) {
    const api = createDiscoveryApi(origin, async () => http(status, { error: { code, message: 'raw fixture' } }));
    assert.deepEqual(await api.detail(token, id), failed(reason));
    assert.doesNotMatch(discoveryMessages[reason], /raw fixture/);
  }
  const badBody = createDiscoveryApi(origin, async () => ({ status: 401, json() { throw new Error('unreadable'); } }));
  assert.deepEqual(await badBody.list(token), failed('invalid-session'));
});

test('discovery handles redirects, malformed bodies, connection loss, timeouts and cancellation', async () => {
  const cancelled = new AbortController();
  const pending = createDiscoveryApi(origin, async () => new Promise(() => {}), 10);
  const timeout = await pending.list(token);
  assert.deepEqual(timeout, failed('timeout'));
  const request = pending.detail(token, id, cancelled.signal);
  cancelled.abort();
  assert.deepEqual(await request, failed('cancelled'));
  const network = createDiscoveryApi(origin, async () => { throw new Error('fixture network error'); });
  assert.deepEqual(await network.list(token), failed('network'));
  for (const res of [
    http(200, { data: [] }, { redirected: true }),
    http(200, { data: [] }, { url: 'https://wrong.example.test' }),
    { status: 200, json() { throw new SyntaxError('bad json'); } },
  ]) {
    assert.deepEqual(await createDiscoveryApi(origin, async () => res).list(token), failed('unexpected'));
  }
});

test('cards and details display independent status, exact DKK and participant counts', () => {
  const pending = discoveryCard(activity());
  assert.deepEqual(pending, {
    sport: 'Badminton', venue: 'Harbor Sports Hall', location: 'Odense', court: 'Hall A (court)',
    start: '2099-01-15 18:00 (UTC+01:00)', price: '50.50 DKK', participants: '2 / 8', confirmation: 'Pending',
  });
  const confirmed = discoveryDetails(activity({ confirmation_status: 'confirmed', price_minor: 0 }));
  assert.equal(confirmed.joinDisabled, false);
  const rows = Object.fromEntries(confirmed.rows);
  assert.equal(rows['Price per player'], '0.00 DKK');
  assert.equal(rows['Confirmation status'], 'Confirmed');
  assert.equal(rows['Enrollment availability'], 'Available');
  assert.equal(rows['Current participant count'], '2');
  assert.equal(rows['Remaining capacity'], '6');
  assert.equal(rows['Enrollment deadline'], '2099-01-15 16:00 (UTC+01:00)');
  assert.equal(rows['Cancellation deadline'], '2099-01-15 15:00 (UTC+01:00)');
  assert.equal(discoveryCard(activity({ price_minor: Number.MAX_SAFE_INTEGER })).price, '90071992547409.91 DKK');
  assert.match(discoveryEmptyMessage(), /No activities are currently available/);
  assert.match(discoveryEmptyMessage({ sport: 'football' }), /No available activities match this sport/);
});

test('every unavailable detail explains the server state and leaves join disabled', () => {
  for (const [availability, label, explanation] of [
    ['full', 'Full', /places are currently held/],
    ['payment_processing', 'Payment processing', /paused during initial payment/],
    ['closed', 'Closed', /deadline has passed/],
    ['cancelled', 'Cancelled', /activity has been cancelled/],
  ]) {
    const detail = discoveryDetails(activity({ enrollment_availability: availability }));
    assert.equal(detail.joinDisabled, true);
    assert.equal(Object.fromEntries(detail.rows)['Enrollment availability'], label);
    assert.match(detail.notice, explanation);
  }
  assert.match(discoveryMessages['not-found'], /Return to Discover/);
});

test('activity details and My Games present Full independently of confirmation and enrollment closure', () => {
  const full = activity({
    participant_count: 8, remaining_capacity: 0, enrollment_availability: 'full', confirmation_status: 'confirmed',
  });
  assert.deepEqual(fullCapacityRow(full), ['Enrollment availability', 'Full']);
  const details = discoveryDetails(full);
  assert.equal(Object.fromEntries(details.rows)['Enrollment availability'], 'Full');
  assert.equal(Object.fromEntries(details.rows)['Confirmation status'], 'Confirmed');
  assert.equal(details.joinDisabled, true);

  const closed = { ...full, enrollment_availability: 'closed' };
  assert.deepEqual(fullCapacityRow(closed), ['Capacity', 'Full']);
  const closedDetails = Object.fromEntries(discoveryDetails(closed).rows);
  assert.equal(closedDetails.Capacity, 'Full');
  assert.equal(closedDetails['Enrollment availability'], 'Closed');
  const processing = discoveryDetails({
    ...full, enrollment_availability: 'payment_processing', confirmation_status: 'payment_processing',
  });
  assert.equal(Object.fromEntries(processing.rows).Capacity, 'Full');
  assert.equal(Object.fromEntries(processing.rows)['Enrollment availability'], 'Payment processing');
  assert.equal(processing.joinDisabled, true);
  assert.equal(fullCapacityRow(activity()), undefined);
});

test('Copenhagen rendering distinguishes the repeated hour and is independent of the runtime timezone', () => {
  const repeated = discoveryDetails(activity({ starts_at: '2026-10-25T00:30:00Z', ends_at: '2026-10-25T01:30:00Z' }));
  const rows = Object.fromEntries(repeated.rows);
  assert.equal(rows.Start, '2026-10-25 02:30 (UTC+02:00)');
  assert.equal(rows.End, '2026-10-25 02:30 (UTC+01:00)');

  const fixture = JSON.stringify(activity({ starts_at: '2026-03-29T01:30:00Z' }));
  const moduleUrl = new URL('../src/discoveryPresentation.ts', import.meta.url).href;
  const script = `import { discoveryCard } from ${JSON.stringify(moduleUrl)}; console.log(discoveryCard(${fixture}).start);`;
  for (const tz of ['UTC', 'America/New_York', 'Asia/Tokyo']) {
    const formatted = execFileSync(process.execPath, ['--experimental-default-type=module', '--eval', script],
      { env: { ...process.env, TZ: tz }, encoding: 'utf8' });
    assert.equal(formatted.trim(), '2026-03-29 03:30 (UTC+02:00)');
  }
});

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

function harness(initial = player, focused = true) {
  let account = initial;
  let stored = { token, expiresAt: 4_000_000 };
  let check;
  let checks = 0;
  const calls = [];
  function track(kind, key, credential, signal) {
    const response = deferred();
    calls.push({ kind, key, credential, signal, resolve: response.resolve });
    return response.promise;
  }
  const controller = new SessionController({
    async me() { checks++; return check ? await check.promise : ok(account); },
  }, {
    async read() { return stored; },
    async clear() { stored = null; },
  }, { now: () => 0, schedule: () => () => {} }, undefined, {
    list: (credential, filters, signal) => track('list', filters, credential, signal),
    detail: (credential, activityId, signal) => track('detail', activityId, credential, signal),
  });
  controller.discovery.setFocused(focused);
  return {
    controller, calls, view: controller.discovery.getSnapshot,
    setAccount(value) { account = value; }, setCheck(value) { check = value; }, checks: () => checks,
  };
}

test('a focused verified player loads, retries, filters, clears, and refreshes without retaining stale rows', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  assert.equal(h.view(), null);
  await h.controller.restore();
  assert.equal(h.view().page.result.kind, 'loading');
  assert.equal(h.calls[0].credential, token);
  h.calls[0].resolve(failed('network'));
  await settle();
  assert.deepEqual(h.view().page.result, { kind: 'error', reason: 'network' });
  void discovery.refresh();
  h.calls[1].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view().page.result.kind, 'ready');

  discovery.editFilter('sport', 'badminton&sport=tennis');
  discovery.applyFilters();
  assert.match(h.view().filterError, /lowercase sport slug/);
  assert.equal(h.calls.length, 2);
  discovery.editFilter('sport', 'football');
  discovery.applyFilters();
  assert.equal(h.view().filters.sport, 'football');
  assert.equal(h.view().page.result.kind, 'loading');
  assert.equal(h.calls[2].key.sport, 'football');
  h.calls[2].resolve(ok([]));
  await settle();
  assert.deepEqual(h.view().page.result, { kind: 'ready', data: [] });
  discovery.clearFilters();
  assert.deepEqual(h.calls[3].key, {});
  assert.equal(h.view().inputs.sport, '');
  h.calls[3].resolve(ok([]));
  await settle();
  assert.equal(h.view().filters.sport, undefined);
});

test('combined filter changes, clearing and refresh ignore superseded results', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('sport', 'badminton');
  discovery.editFilter('location', 'Odense');
  discovery.editFilter('date', '2028-02-30');
  discovery.applyFilters();
  assert.match(h.view().filterError, /YYYY-MM-DD/);
  assert.equal(h.calls.length, 1);

  discovery.editFilter('date', '2028-02-29');
  discovery.applyFilters();
  assert.equal(h.calls[0].signal.aborted, true);
  const combined = { sport: 'badminton', location: 'Odense', date: '2028-02-29' };
  assert.deepEqual(h.calls[1].key, combined);
  assert.deepEqual(h.view().filters, combined);
  assert.match(discoveryEmptyMessage(combined), /match these filters/);
  assert.equal(h.view().page.result.kind, 'loading');

  discovery.editFilter('location', 'Nyborg');
  void discovery.refresh();
  assert.equal(h.calls[1].signal.aborted, true);
  assert.deepEqual(h.calls[2].key, combined);
  discovery.applyFilters();
  assert.equal(h.calls[2].signal.aborted, true);
  assert.deepEqual(h.calls[3].key, { ...combined, location: 'Nyborg' });
  h.calls[3].resolve(ok([]));
  await settle();
  h.calls[1].resolve(ok([activity()]));
  h.calls[2].resolve(failed('invalid-session'));
  await settle();
  assert.deepEqual(h.view().page.result, { kind: 'ready', data: [] });

  void discovery.refresh();
  discovery.clearFilters();
  assert.equal(h.calls[4].signal.aborted, true);
  assert.deepEqual(h.calls[5].key, {});
  assert.deepEqual(h.view().inputs, { sport: '', location: '', date: '' });
  h.calls[5].resolve(ok([activity({ id: secondId })]));
  h.calls[4].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view().page.result.data[0].id, secondId);
});

test('notification links open unavailable details and preserve the applied Discover filters', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('location', 'Odense');
  discovery.applyFilters();
  h.calls[1].resolve(ok([]));
  await settle();
  discovery.setFocused(false);
  discovery.openPublished(id);
  assert.equal(h.calls.length, 2);
  discovery.setFocused(true);
  assert.equal(h.calls[2].key, id);
  h.calls[2].resolve(ok(activity({
    confirmation_status: 'cancelled', enrollment_availability: 'cancelled',
  })));
  await settle();
  assert.equal(discoveryDetails(h.view().page.result.data).joinDisabled, true);
  discovery.back();
  assert.equal(h.calls[3].kind, 'list');
  assert.equal(h.calls[3].key.location, 'Odense');
});

test('details use a new request and back reloads the original filter after a stale result closes', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('sport', 'badminton');
  discovery.applyFilters();
  h.calls[1].resolve(ok([activity()]));
  await settle();
  discovery.open(id);
  assert.equal(h.calls[2].kind, 'detail');
  assert.equal(h.calls[2].key, id);
  assert.deepEqual(h.view().page.result, { kind: 'loading' });
  h.calls[2].resolve(ok(activity({ enrollment_availability: 'closed' })));
  await settle();
  assert.equal(h.view().page.result.data.enrollment_availability, 'closed');
  assert.equal(discoveryDetails(h.view().page.result.data).joinDisabled, true);
  void discovery.refresh();
  h.calls[3].resolve(failed('not-found'));
  await settle();
  assert.deepEqual(h.view().page.result, { kind: 'error', reason: 'not-found' });
  discovery.back();
  assert.equal(h.view().filters.sport, 'badminton');
  assert.equal(h.calls[4].key.sport, 'badminton');
  h.calls[4].resolve(ok([]));
  await settle();
  assert.deepEqual(h.view().page.result, { kind: 'ready', data: [] });
});

test('out-of-order responses from superseded filters, detail navigation and lost focus are ignored', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('sport', 'badminton');
  discovery.applyFilters();
  assert.equal(h.calls[0].signal.aborted, true);
  h.calls[1].resolve(ok([activity()]));
  h.calls[0].resolve(ok([activity({ id: secondId })]));
  await settle();
  assert.equal(h.view().page.result.data[0].id, id);
  discovery.open(id);
  discovery.back();
  assert.equal(h.calls[2].signal.aborted, true);
  h.calls[2].resolve(ok(activity({ enrollment_availability: 'full' })));
  await settle();
  assert.equal(h.view().page.kind, 'list');
  assert.equal(h.view().page.result.kind, 'loading');
  discovery.setFocused(false);
  assert.equal(h.calls[3].signal.aborted, true);
  h.calls[3].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view(), null);
  discovery.setFocused(true);
  assert.equal(h.calls[4].key.sport, 'badminton');
  assert.equal(h.view().page.result.kind, 'loading');
});

test('foreground checks hide protected data and preserve selection only after the same player is verified', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('sport', 'badminton');
  discovery.editFilter('location', 'Odense');
  discovery.editFilter('date', '2099-01-15');
  discovery.applyFilters();
  h.calls[1].resolve(ok([activity()]));
  await settle();
  discovery.open(id);
  const me = deferred();
  h.setCheck(me);
  h.controller.foreground();
  assert.equal(navigationFor(h.controller.getSnapshot()), null);
  assert.equal(h.view(), null);
  assert.equal(h.calls[2].signal.aborted, true);
  h.calls[2].resolve(ok(activity()));
  await settle();
  assert.equal(h.view(), null);
  me.resolve(ok(player));
  await settle();
  assert.deepEqual(h.view().filters, { sport: 'badminton', location: 'Odense', date: '2099-01-15' });
  assert.equal(h.view().page.id, id);
  assert.equal(h.calls[3].kind, 'detail');
  assert.equal(h.view().page.result.kind, 'loading');
  h.calls[3].resolve(ok(activity({ enrollment_availability: 'cancelled' })));
  await settle();
  assert.equal(h.view().page.result.data.enrollment_availability, 'cancelled');
});

test('sign-out, a different player, and a manager role remove protected discovery state', async () => {
  const h = harness();
  const discovery = h.controller.discovery;
  await h.controller.restore();
  discovery.editFilter('sport', 'badminton');
  discovery.editFilter('location', 'Odense');
  discovery.editFilter('date', '2099-01-15');
  discovery.applyFilters();
  h.setAccount({ ...player, id: secondId });
  await h.controller.restore();
  assert.equal(h.calls[1].signal.aborted, true);
  assert.deepEqual(h.view().filters, {});
  assert.deepEqual(h.view().inputs, { sport: '', location: '', date: '' });
  h.calls[1].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view().page.result.kind, 'loading');

  h.setAccount(manager);
  await h.controller.restore();
  assert.equal(h.calls[2].signal.aborted, true);
  assert.equal(h.view(), null);
  assert.equal(navigationFor(h.controller.getSnapshot()), 'venue_manager');
  h.calls[2].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view(), null);
  h.setAccount(player);
  await h.controller.restore();
  assert.equal(h.view().filters.sport, undefined);
  await h.controller.logout();
  assert.equal(h.calls[3].signal.aborted, true);
  h.calls[3].resolve(ok([activity()]));
  await settle();
  assert.equal(h.view(), null);
  assert.equal(h.controller.getSnapshot().kind, 'unauthenticated');
});

test('401 clears the session and 403 rechecks persisted authority without allowing a retry loop', async () => {
  const ended = harness();
  await ended.controller.restore();
  ended.calls[0].resolve(failed('invalid-session'));
  await settle();
  assert.equal(ended.view(), null);
  assert.equal(ended.controller.getSnapshot().kind, 'unauthenticated');
  assert.match(ended.controller.getSnapshot().error, /Sign in again/);

  const denied = harness();
  await denied.controller.restore();
  denied.calls[0].resolve(failed('role-forbidden'));
  await settle();
  assert.equal(denied.checks(), 2);
  denied.calls[1].resolve(failed('role-forbidden'));
  await settle();
  assert.equal(denied.checks(), 2);
  assert.equal(denied.view().page.result.reason, 'role-forbidden');

  const changed = harness();
  await changed.controller.restore();
  changed.setAccount(manager);
  changed.calls[0].resolve(failed('role-forbidden'));
  await settle();
  assert.equal(changed.view(), null);
  assert.equal(navigationFor(changed.controller.getSnapshot()), 'venue_manager');
});
