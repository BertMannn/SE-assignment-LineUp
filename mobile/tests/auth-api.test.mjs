import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import test from 'node:test';
import { authMessages, createAuthApi } from '../src/authApi.ts';

const origin = 'https://lineup.example.invalid:8443';
const player = {
  id: '98cef97c-1d3e-4d43-b9f0-d068a1f05583', email: 'player@example.test',
  role: 'player', authorized_venue_id: null,
};
const manager = {
  ...player, role: 'venue_manager',
  authorized_venue_id: '98cef97c-1d3e-4d43-b9f0-d068a1f05584',
};
const token = Array.from({ length: 3 }, () => randomBytes(16).toString('base64url')).join('.');
const credentials = { email: ' PLAYER@example.test ', password: ' ' + randomBytes(16).toString('hex') + ' ' };
const session = { access_token: token, token_type: 'Bearer', expires_in: 3600, account: manager };
const reply = (status, json) => ({ status, json: async () => json });
const envelope = (data) => ({ data });

test('registration and login send unchanged credentials on fixed HTTPS paths', async () => {
  const calls = [];
  const api = createAuthApi(origin + '/', async (url, options) => {
    calls.push([url, options]);
    return calls.length === 1 ? reply(201, envelope(player)) : reply(200, envelope(session));
  });
  assert.deepEqual(await api.register({ ...credentials, role: 'venue_manager' }), { ok: true, data: player });
  assert.deepEqual(await api.login(credentials), { ok: true, data: session });
  assert.deepEqual(calls.map(([url]) => url), [origin + '/api/v1/auth/register', origin + '/api/v1/auth/login']);
  for (const [, request] of calls) {
    assert.equal(request.method, 'POST');
    assert.deepEqual(JSON.parse(request.body), credentials);
    assert.equal(request.credentials, 'omit');
    assert.equal(request.redirect, 'error');
    assert.deepEqual(request.headers, { Accept: 'application/json', 'Content-Type': 'application/json' });
  }
});

test('current account sends a Bearer header and no body or query', async () => {
  const api = createAuthApi(origin, async (url, request) => {
    assert.equal(url, origin + '/api/v1/me');
    assert.equal(request.method, 'GET');
    assert.equal(request.body, undefined);
    assert.equal(request.headers.Authorization, 'Bearer ' + token);
    assert.equal(request.credentials, 'omit');
    assert.equal(request.redirect, 'error');
    return reply(200, envelope(manager));
  });
  assert.deepEqual(await api.me(token), { ok: true, data: manager });
});

test('rejects invalid account and login representations at runtime', async () => {
  for (const account of [
    { ...player, id: 'invalid' }, { ...player, email: 123 },
    { ...player, role: 'admin' }, { ...player, authorized_venue_id: manager.authorized_venue_id },
    { ...manager, authorized_venue_id: null }, { ...player, password_hash: 'unexpected' },
  ]) {
    const api = createAuthApi(origin, async () => reply(200, envelope(account)));
    assert.deepEqual(await api.me(token), { ok: false, reason: 'unexpected' });
  }
  for (const value of [
    { ...session, expires_in: '3600' }, { ...session, expires_in: 0 },
    { ...session, token_type: 'Basic' }, { ...session, access_token: 'broken' },
    { ...session, account: [] }, { ...session, extra: true },
  ]) {
    const api = createAuthApi(origin, async () => reply(200, envelope(value)));
    assert.deepEqual(await api.login(credentials), { ok: false, reason: 'unexpected' });
  }
  for (const data of [manager, { ...player, access_token: token }]) {
    const api = createAuthApi(origin, async () => reply(201, envelope(data)));
    assert.deepEqual(await api.register(credentials), { ok: false, reason: 'unexpected' });
  }
  const wrongStatus = createAuthApi(origin, async () => reply(200, envelope(player)));
  assert.deepEqual(await wrongStatus.register(credentials), { ok: false, reason: 'unexpected' });
});

test('uses safe operation-specific error categories and ignores server-supplied messages', async () => {
  const cases = [
    ['login', 401, 'INVALID_CREDENTIALS', 'invalid-credentials'],
    ['register', 409, 'EMAIL_ALREADY_REGISTERED', 'duplicate-email'],
    ['register', 422, 'VALIDATION_ERROR', 'validation'],
    ['me', 401, 'AUTH_REQUIRED', 'invalid-session'],
    ['me', 401, 'INVALID_TOKEN', 'invalid-session'],
    ['me', 503, 'TEMPORARILY_UNAVAILABLE', 'unavailable'],
    ['me', 500, 'INTERNAL_ERROR', 'unexpected'],
    ['me', 401, 'UNRECOGNIZED', 'unexpected'],
    ['me', 503, 'INVALID_TOKEN', 'unexpected'],
    ['login', 401, 'INVALID_TOKEN', 'unexpected'],
  ];
  for (const [operation, status, code, reason] of cases) {
    const api = createAuthApi(origin, async () => reply(status, {
      error: { code, message: token, fields: { password: credentials.password } },
    }));
    const result = await api[operation](operation === 'me' ? token : credentials);
    assert.deepEqual(result, { ok: false, reason });
    assert.ok(!authMessages[reason].includes(token));
    assert.ok(!authMessages[reason].includes(credentials.password));
  }
});

test('rejects redirects and unexpected final URLs without retrying', async () => {
  for (const response of [
    { status: 307 }, { status: 200, redirected: true },
    { status: 200, url: 'https://other.example.invalid/api/v1/auth/login' },
  ]) {
    let calls = 0;
    const api = createAuthApi(origin, async (_url, request) => {
      calls++;
      assert.equal(request.redirect, 'error');
      return { ...response, json: () => assert.fail('Read a redirected response') };
    });
    assert.deepEqual(await api.login(credentials), { ok: false, reason: 'unexpected' });
    assert.equal(calls, 1);
  }
});

test('rejects insecure origins and malformed bearer values before sending any request', async () => {
  const noRequest = async () => assert.fail('Request was dispatched');
  for (const invalid of [undefined, 'http://lineup.example.invalid', origin + '/path', origin + '?q=1']) {
    assert.deepEqual(await createAuthApi(invalid, noRequest).login(credentials), {
      ok: false, reason: 'configuration',
    });
  }
  assert.deepEqual(await createAuthApi(origin, noRequest).me('invalid token'), {
    ok: false, reason: 'unexpected',
  });
});

test('distinguishes transport errors, malformed JSON, body timeout and cancellation', async () => {
  const network = createAuthApi(origin, async () => { throw new Error(token); });
  assert.deepEqual(await network.login(credentials), { ok: false, reason: 'network' });
  const malformed = createAuthApi(origin, async () => ({
    status: 200, json: async () => { throw new SyntaxError(credentials.password); },
  }));
  assert.deepEqual(await malformed.login(credentials), { ok: false, reason: 'unexpected' });
  let signal;
  const stalls = createAuthApi(origin, async (_url, options) => {
    signal = options.signal;
    return { status: 200, json: () => new Promise(() => {}) };
  }, 10);
  assert.deepEqual(await stalls.login(credentials), { ok: false, reason: 'timeout' });
  assert.equal(signal.aborted, true);
  const controller = new AbortController();
  const request = stalls.me(token, controller.signal);
  controller.abort();
  assert.deepEqual(await request, { ok: false, reason: 'cancelled' });
  assert.equal(signal.aborted, true);
});
