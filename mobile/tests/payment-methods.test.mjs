import assert from 'node:assert/strict';
import { test } from 'node:test';
import { PaymentMethodsController } from '../src/paymentMethods.ts';
import { createPaymentMethodsApi } from '../src/paymentMethodsApi.ts';
import { SessionController } from '../src/session.ts';

const origin = 'https://lineup.example.test:8447';
const token = 'fixture.access.token';
const method = { id: '00000000-0000-4000-8000-000000000001', kind: 'simulated', registered_at: '2026-12-11T12:00:00.000001Z' };
const second = { ...method, id: '00000000-0000-4000-8000-000000000002', registered_at: '2026-12-11T12:00:00.000002Z' };
const player = { id: method.id, email: 'player@example.test', role: 'player', authorized_venue_id: null };
const manager = { ...player, role: 'venue_manager', authorized_venue_id: second.id };
const ok = data => ({ ok: true, data });
const failed = reason => ({ ok: false, reason });
const response = (status, data) => ({ status, async json() { return data; } });
const settled = () => new Promise(resolve => setImmediate(resolve));
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

test('payment methods send exact authenticated HTTPS GET and POST with an empty JSON object', async () => {
  const calls = [];
  const api = createPaymentMethodsApi(origin, async (url, options) => {
    calls.push({ url, options });
    return options.method === 'GET' ? response(200, { data: [] }) : response(201, { data: method });
  });
  assert.deepEqual(await api.list(token), ok([]));
  assert.deepEqual(await api.register(token), ok(method));
  for (const { url, options } of calls) {
    assert.equal(url, origin + '/api/v1/me/payment-methods');
    assert.equal(options.headers.Authorization, 'Bearer ' + token);
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
  }
  assert.equal(calls[0].options.method, 'GET');
  assert.equal(calls[0].options.body, undefined);
  assert.equal(calls[1].options.method, 'POST');
  assert.equal(calls[1].options.headers['Content-Type'], 'application/json');
  assert.equal(calls[1].options.body, '{}');
});

test('payment responses validate exact fields, UTC timestamps, uniqueness, order and success status', async () => {
  let reply;
  const api = createPaymentMethodsApi(origin, async () => reply);
  reply = response(200, { data: [method, second] });
  assert.deepEqual(await api.list(token), ok([method, second]));
  for (const data of [
    [second, method], [method, method], [method, { ...second, id: method.id }], {},
    [{ ...method, provider_reference: 'private-test-value' }], [{ ...method, kind: 'card' }],
    [{ ...method, id: 'bad' }], [{ ...method, registered_at: '2026-02-30T12:00:00Z' }],
    [{ ...method, registered_at: '2026-12-11T12:00:00+01:00' }],
  ]) {
    reply = response(200, { data });
    assert.deepEqual(await api.list(token), failed('unexpected'));
  }
  reply = response(201, { data: method, extra: true });
  assert.deepEqual(await api.register(token), failed('unexpected'));
  reply = response(200, { data: method });
  assert.deepEqual(await api.register(token), failed('unexpected'));
});

function controllerFor(list, register) {
  const methods = new PaymentMethodsController();
  methods.setAccess({ accountId: player.id, list, register });
  methods.setFocused(true);
  return methods;
}

test('loading and empty list lead to successful registration, selection and reconciliation', async () => {
  let rows = [];
  const methods = controllerFor(async () => ok(rows), async () => ok(method));
  assert.equal(methods.getSnapshot().phase, 'loading');
  await settled();
  assert.deepEqual(methods.getSnapshot().methods, []);
  await methods.register();
  methods.select(second.id);
  assert.equal(methods.getSnapshot().selected, undefined);
  methods.select(method.id);
  assert.equal(methods.getSnapshot().selected, method.id);
  rows = [method, second];
  await methods.refresh();
  assert.equal(methods.getSnapshot().selected, method.id);
  rows = [second];
  await methods.refresh();
  assert.equal(methods.getSnapshot().selected, undefined);
});

test('uncertain response prevents duplicate POSTs and recovers by GET without replay', async () => {
  const post = deferred();
  const recovery = deferred();
  const calls = [];
  const methods = controllerFor(() => {
    calls.push('GET');
    return calls.length === 1 ? Promise.resolve(ok([])) : recovery.promise;
  }, () => {
    calls.push('POST');
    return calls.filter(item => item === 'POST').length === 1 ? post.promise : Promise.resolve(ok(second));
  });
  await settled();
  const running = methods.register();
  await methods.register();
  post.resolve(failed('timeout'));
  await settled();
  await methods.register();
  assert.deepEqual(calls, ['GET', 'POST', 'GET']);
  assert.equal(methods.getSnapshot().recovery, 'required');
  recovery.resolve(ok([method]));
  await running;
  assert.equal(methods.getSnapshot().recovery, 'checked');
  methods.select(method.id);
  assert.equal(methods.getSnapshot().selected, method.id);
  assert.deepEqual(calls, ['GET', 'POST', 'GET']);
  await methods.register();
  assert.deepEqual(calls, ['GET', 'POST', 'GET', 'POST']);
  assert.deepEqual(methods.getSnapshot().methods, [method, second]);
});

test('failed recovery permits a GET retry only until it succeeds', async () => {
  const calls = [];
  const methods = controllerFor(async () => {
    calls.push('GET');
    return calls.length === 3 ? failed('network') : ok([]);
  }, async () => {
    calls.push('POST');
    return failed('unexpected');
  });
  await settled();
  await methods.register();
  assert.equal(methods.getSnapshot().recovery, 'required');
  assert.match(methods.getSnapshot().error, /refresh/i);
  await methods.register();
  assert.deepEqual(calls, ['GET', 'POST', 'GET']);
  await methods.refresh();
  assert.equal(methods.getSnapshot().recovery, 'checked');
  assert.deepEqual(calls, ['GET', 'POST', 'GET', 'GET']);
});

async function sessionFor(list, register) {
  let account = player;
  let stored = { token, expiresAt: 3600000 };
  const storage = {
    async read() { return stored; },
    async clear() { stored = null; },
  };
  const session = new SessionController({ async me() { return ok(account); } }, storage,
    { now: () => 0, schedule: () => () => {} }, undefined, undefined, { list, register });
  session.paymentMethods.setFocused(true);
  await session.restore();
  await settled();
  return { session, methods: session.paymentMethods, change: next => { account = next; }, saved: () => stored };
}

test('session expiry clears methods, selection and stored credentials', async () => {
  let expired = false;
  const { session, methods, saved } = await sessionFor(async () => expired ? failed('invalid-session') : ok([method]));
  methods.select(method.id);
  expired = true;
  await methods.refresh();
  assert.equal(methods.getSnapshot(), null);
  assert.equal(session.getSnapshot().kind, 'unauthenticated');
  assert.equal(saved(), null);
});

test('another account and manager role never inherit method selection or obsolete list results', async () => {
  let calls = 0;
  const old = deferred();
  const { session, methods, change } = await sessionFor(async () => {
    calls++;
    return calls === 1 ? ok([method]) : calls === 2 ? old.promise : ok([second]);
  });
  methods.select(method.id);
  const obsolete = methods.refresh();
  change({ ...player, id: second.id });
  await session.restore();
  old.resolve(ok([method]));
  await obsolete;
  assert.deepEqual(methods.getSnapshot().methods, [second]);
  assert.equal(methods.getSnapshot().selected, undefined);
  change({ ...manager, id: second.id });
  await session.restore();
  assert.equal(methods.getSnapshot(), null);
  await methods.refresh();
  await methods.register();
  assert.equal(calls, 3);
});

test('sign-out discards an obsolete POST receipt and prevents its recovery request', async () => {
  const post = deferred();
  let calls = 0;
  const { session, methods } = await sessionFor(async () => { calls++; return ok([]); }, () => post.promise);
  const registration = methods.register();
  await session.logout();
  post.resolve(ok(method));
  await registration;
  assert.equal(methods.getSnapshot(), null);
  assert.equal(calls, 1);
});

test('foreground revalidation hides protected methods and treats an interrupted POST as uncertain', async () => {
  const post = deferred();
  const get = deferred();
  let calls = 0;
  const { session, methods } = await sessionFor(() => ++calls === 1 ? Promise.resolve(ok([])) : get.promise,
    () => post.promise);
  const registration = methods.register();
  session.foreground();
  assert.equal(methods.getSnapshot(), null);
  await settled();
  assert.equal(methods.getSnapshot().recovery, 'required');
  assert.equal(methods.getSnapshot().methods, undefined);
  post.resolve(ok(second));
  get.resolve(ok([method]));
  await registration;
  await settled();
  assert.deepEqual(methods.getSnapshot().methods, [method]);
  assert.equal(methods.getSnapshot().recovery, 'checked');
});
