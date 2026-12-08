import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import test from 'node:test';
import { credentialsError, navigationFor, SessionController } from '../src/session.ts';
import { createSessionStorage } from '../src/sessionStorage.ts';

const player = {
  id: '98cef97c-1d3e-4d43-b9f0-d068a1f05583', email: 'player@example.test',
  role: 'player', authorized_venue_id: null,
};
const manager = {
  ...player, role: 'venue_manager',
  authorized_venue_id: '98cef97c-1d3e-4d43-b9f0-d068a1f05584',
};
const token = () => Array.from({ length: 3 }, () => randomBytes(16).toString('base64url')).join('.');
const firstToken = token();
const credentials = { email: ' PLAYER@example.test ', password: ' ' + randomBytes(16).toString('hex') + ' ' };
const ok = (data) => ({ ok: true, data });
const failure = (reason) => ({ ok: false, reason });
const loginSession = (account, access_token = firstToken) => ({
  account, access_token, token_type: 'Bearer', expires_in: 3600,
});
const tick = () => new Promise((resolve) => setImmediate(resolve));
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness(t, { stored = null, account = player, override = {} } = {}) {
  let value = stored;
  const writes = [];
  let reads = 0;
  let clears = 0;
  let now = 1000;
  let timer;
  const meCalls = [];
  const storage = {
    read: async () => { reads++; return value; },
    write: async (item) => { writes.push(item); value = item; },
    clear: async () => { clears++; value = null; },
  };
  const api = {
    login: async () => ok(loginSession(account)),
    register: async () => ok(player),
    me: async (accessToken) => { meCalls.push(accessToken); return ok(account); },
    ...override,
  };
  const controller = new SessionController(api, storage, {
    now: () => now,
    schedule(callback, delay) {
      const current = { callback, delay };
      timer = current;
      return () => { if (timer === current) timer = undefined; };
    },
  });
  t.after(() => controller.stop());
  return {
    controller, api, storage, writes, meCalls,
    state: controller.getSnapshot,
    nav: () => navigationFor(controller.getSnapshot()),
    get stored() { return value; },
    get reads() { return reads; },
    get clears() { return clears; },
    get timer() { return timer; },
    set time(value) { now = value; },
  };
}

test('origin-bound SecureStore record persists only token and local deadline', async () => {
  const values = new Map();
  const secure = {
    get: async (key) => values.get(key) ?? null,
    set: async (key, value) => values.set(key, value),
    remove: async (key) => values.delete(key),
  };
  const origin = 'https://lineup.example.invalid:8443';
  const store = createSessionStorage(origin, secure);
  assert.equal(await store.read(), null);
  const record = { token: firstToken, expiresAt: 12345 };
  await store.write({ ...record, account: manager, credentials });
  assert.deepEqual(JSON.parse([...values.values()][0]), { origin, ...record });
  assert.deepEqual(await createSessionStorage(origin, secure).read(), record);
  assert.equal(await createSessionStorage('https://different.example.invalid', secure).read(), null);
  await store.clear();
  assert.equal(await store.read(), null);
});

test('broken SecureStore values and native failures do not fall back', async () => {
  const secure = { get: async () => 'broken', set: async () => {}, remove: async () => {} };
  const store = createSessionStorage('https://lineup.example.invalid', secure);
  await assert.rejects(store.read(), /unreadable/);
  secure.get = async () => { throw new Error('native read failed'); };
  await assert.rejects(store.read(), /native read failed/);
});

test('startup without a stored token stays unauthenticated', async (t) => {
  const h = harness(t);
  assert.equal(h.nav(), null);
  await h.controller.restore();
  assert.equal(h.state().kind, 'unauthenticated');
  assert.equal(h.nav(), null);
  assert.deepEqual(h.meCalls, []);
});

test('startup grants navigation only after the backend validates the stored token', async (t) => {
  const me = deferred();
  const h = harness(t, {
    stored: { token: firstToken, expiresAt: 3000 }, override: { me: () => me.promise },
  });
  const restoration = h.controller.restore();
  await tick();
  assert.equal(h.state().kind, 'restoring');
  assert.equal(h.nav(), null);
  me.resolve(ok(manager));
  await restoration;
  assert.equal(h.nav(), 'venue_manager');
  assert.equal(h.state().account, manager);
  assert.equal(h.writes.length, 0);
});

for (const cause of ['expired token', 'invalid token', 'deleted account']) {
  test('startup removes a rejected stored session for ' + cause, async (t) => {
    const h = harness(t, {
      stored: { token: firstToken, expiresAt: 500 }, override: { me: async () => failure('invalid-session') },
    });
    await h.controller.restore();
    assert.equal(h.state().kind, 'unauthenticated');
    assert.match(h.state().error, /session has ended/);
    assert.equal(h.stored, null);
    assert.equal(h.nav(), null);
  });
}

for (const reason of ['network', 'unavailable', 'timeout', 'unexpected']) {
  test('startup preserves the saved token and allows retry after ' + reason, async (t) => {
    const stored = { token: firstToken, expiresAt: 3000 };
    const h = harness(t, { stored, override: { me: async () => failure(reason) } });
    await h.controller.restore();
    assert.equal(h.state().kind, 'restore-error');
    assert.equal(h.nav(), null);
    assert.equal(h.stored, stored);
    assert.equal(h.clears, 0);
    h.api.me = async () => ok(player);
    await h.controller.restore();
    assert.equal(h.nav(), 'player');
  });
}

test('a SecureStore read failure is retryable and leaves navigation closed', async (t) => {
  const h = harness(t, { stored: { token: firstToken, expiresAt: 3000 } });
  const read = h.storage.read;
  h.storage.read = async () => { throw new Error(firstToken); };
  await h.controller.restore();
  assert.equal(h.state().kind, 'restore-error');
  assert.ok(!h.state().error.includes(firstToken));
  assert.equal(h.nav(), null);
  assert.equal(h.clears, 0);
  h.storage.read = read;
  await h.controller.restore();
  assert.equal(h.nav(), 'player');
});

for (const account of [player, manager]) {
  test('login persists the token before exposing ' + account.role + ' navigation', async (t) => {
    const h = harness(t, { account });
    await h.controller.restore();
    const nativeWrite = deferred();
    const write = h.storage.write;
    h.storage.write = async (item) => { await nativeWrite.promise; await write(item); };
    const signIn = h.controller.submit('login', credentials);
    await tick();
    assert.equal(h.state().kind, 'authenticating');
    assert.equal(h.nav(), null);
    nativeWrite.resolve();
    assert.equal(await signIn, true);
    assert.equal(h.nav(), account.role);
    assert.deepEqual(h.writes, [{ token: firstToken, expiresAt: 3_601_000 }]);
    await h.controller.logout();
    assert.equal(h.stored, null);
    assert.equal(h.nav(), null);
    await h.controller.restore();
    assert.equal(h.state().kind, 'unauthenticated');
  });
}

test('failed login and failed secure persistence never create an authenticated session', async (t) => {
  const h = harness(t, { override: { login: async () => failure('invalid-credentials') } });
  await h.controller.restore();
  assert.equal(await h.controller.submit('login', credentials), false);
  assert.match(h.state().error, /incorrect/);
  assert.deepEqual(h.writes, []);
  h.api.login = async () => ok(loginSession(player));
  const write = h.storage.write;
  h.storage.write = async (item) => { await write(item); throw new Error(firstToken); };
  assert.equal(await h.controller.submit('login', credentials), false);
  assert.match(h.state().error, /save the session securely/);
  assert.equal(h.stored, null);
  assert.equal(h.nav(), null);
});

test('failed token deletion closes navigation and blocks login and restore until retry', async (t) => {
  const h = harness(t);
  await h.controller.restore();
  await h.controller.submit('login', credentials);
  const remove = h.storage.clear;
  h.storage.clear = async () => { throw new Error(firstToken); };
  await h.controller.logout();
  assert.equal(h.state().kind, 'logout-error');
  assert.ok(!h.state().error.includes(firstToken));
  assert.equal(h.nav(), null);
  await h.controller.restore();
  assert.equal(h.state().kind, 'logout-error');
  assert.equal(await h.controller.submit('login', credentials), false);
  h.storage.clear = remove;
  await h.controller.logout();
  assert.equal(h.stored, null);
  assert.equal(h.state().kind, 'unauthenticated');
});

test('deadline and foreground revalidation use backend authority and update the current role', async (t) => {
  const h = harness(t);
  await h.controller.restore();
  await h.controller.submit('login', credentials);
  assert.equal(h.timer.delay, 3_600_000);
  const verification = deferred();
  h.api.me = () => verification.promise;
  h.controller.foreground();
  assert.equal(h.nav(), null);
  verification.resolve(ok(manager));
  await tick();
  assert.equal(h.nav(), 'venue_manager');

  h.time = 3_601_001;
  h.api.me = async () => failure('invalid-session');
  h.timer.callback();
  await tick();
  assert.equal(h.nav(), null);
  assert.equal(h.state().kind, 'unauthenticated');
  assert.equal(h.stored, null);
});

test('foreground after background expiry rechecks even if the timer never fired', async (t) => {
  const h = harness(t, { override: { me: async () => failure('invalid-session') } });
  await h.controller.restore();
  await h.controller.submit('login', credentials);
  h.time = 3_700_000;
  h.controller.foreground();
  assert.equal(h.nav(), null);
  await tick();
  assert.equal(h.state().kind, 'unauthenticated');
  assert.equal(h.stored, null);
});

test('logout aborts a pending restoration and its late response cannot overwrite a new login', async (t) => {
  let signal;
  const me = deferred();
  const h = harness(t, {
    stored: { token: firstToken, expiresAt: 3000 },
    override: { me: (_token, currentSignal) => { signal = currentSignal; return me.promise; } },
  });
  const restore = h.controller.restore();
  await tick();
  await h.controller.logout();
  assert.equal(signal.aborted, true);
  const nextToken = token();
  h.api.login = async () => ok(loginSession(manager, nextToken));
  await h.controller.submit('login', credentials);
  me.resolve(failure('invalid-session'));
  await restore;
  assert.equal(h.nav(), 'venue_manager');
  assert.equal(h.stored.token, nextToken);
});

test('overlapping login is blocked and logout invalidates a late login response', async (t) => {
  const response = deferred();
  let signal;
  let attempts = 0;
  const h = harness(t, { override: { login: (_input, currentSignal) => {
    attempts++;
    signal = currentSignal;
    return response.promise;
  } } });
  await h.controller.restore();
  const signIn = h.controller.submit('login', credentials);
  assert.equal(await h.controller.submit('login', credentials), false);
  assert.equal(attempts, 1);
  await h.controller.logout();
  assert.equal(signal.aborted, true);
  response.resolve(ok(loginSession(player)));
  assert.equal(await signIn, false);
  assert.deepEqual(h.writes, []);
  assert.equal(h.stored, null);
});

test('logout serializes removal after a native write already in progress', async (t) => {
  const h = harness(t);
  await h.controller.restore();
  const native = deferred();
  const write = h.storage.write;
  h.storage.write = async (item) => { await native.promise; await write(item); };
  const signIn = h.controller.submit('login', credentials);
  await tick();
  const signOut = h.controller.logout();
  await tick();
  assert.equal(h.clears, 0);
  assert.equal(h.nav(), null);
  native.resolve();
  assert.equal(await signIn, false);
  await signOut;
  assert.equal(h.clears, 1);
  assert.equal(h.stored, null);
});

test('unmount aborts outstanding validation and ignores a late successful response', async (t) => {
  const me = deferred();
  let signal;
  const h = harness(t, {
    stored: { token: firstToken, expiresAt: 3000 },
    override: { me: (_token, currentSignal) => { signal = currentSignal; return me.promise; } },
  });
  const restoring = h.controller.restore();
  await tick();
  h.controller.stop();
  assert.equal(signal.aborted, true);
  me.resolve(ok(player));
  await restoring;
  assert.equal(h.nav(), null);
});

test('a remount waits for cleanup of a secure write that crossed unmount', async (t) => {
  const h = harness(t);
  await h.controller.restore();
  const native = deferred();
  const write = h.storage.write;
  h.storage.write = async (item) => { await native.promise; await write(item); };
  const signIn = h.controller.submit('login', credentials);
  await tick();
  h.controller.stop();
  const remount = h.controller.restore();
  assert.equal(h.nav(), null);
  native.resolve();
  assert.equal(await signIn, false);
  await remount;
  assert.equal(h.stored, null);
  assert.equal(h.state().kind, 'unauthenticated');
  assert.deepEqual(h.meCalls, []);
});

test('a retired expiry callback cannot recheck or invalidate a newer session', async (t) => {
  const h = harness(t);
  await h.controller.restore();
  await h.controller.submit('login', credentials);
  const oldTimer = h.timer;
  await h.controller.logout();
  h.api.login = async () => ok(loginSession(manager, token()));
  await h.controller.submit('login', credentials);
  oldTimer.callback();
  await tick();
  assert.equal(h.nav(), 'venue_manager');
  assert.deepEqual(h.meCalls, []);
});

test('registration preserves input, blocks repeats and does not sign in or persist a token', async (t) => {
  const pending = deferred();
  let submissions = 0;
  const h = harness(t, { override: {
    register(input) { submissions++; assert.deepEqual(input, credentials); return pending.promise; },
    login() { assert.fail('Registration must not log in'); },
  } });
  await h.controller.restore();
  const registering = h.controller.submit('register', credentials);
  assert.equal(await h.controller.submit('register', credentials), false);
  pending.resolve(ok(player));
  assert.equal(await registering, true);
  assert.equal(submissions, 1);
  assert.match(h.state().notice, /Account created/);
  assert.equal(h.nav(), null);
  assert.deepEqual(h.writes, []);
  h.api.register = async () => failure('duplicate-email');
  assert.equal(await h.controller.submit('register', credentials), false);
  assert.match(h.state().error, /already uses/);
});

test('registration and login count Unicode characters with their distinct password bounds', () => {
  for (const [length, expected] of [[14, false], [15, true], [128, true], [129, false]]) {
    assert.equal(!credentialsError('register', { ...credentials, password: '😀'.repeat(length) }), expected);
  }
  for (const [length, expected] of [[0, false], [1, true], [14, true], [128, true], [129, false]]) {
    assert.equal(!credentialsError('login', { ...credentials, password: ' '.repeat(length) }), expected);
  }
});
