import assert from 'node:assert/strict';
import test from 'node:test';
import { validateApiOrigin } from '../src/config.ts';
import { probeHealth } from '../src/health.ts';

const origin = 'https://lineup.example.invalid:8443';

test('requires a public HTTPS origin and normalizes a trailing slash', () => {
  for (const value of [undefined, '', '  ']) {
    assert.deepEqual(validateApiOrigin(value), { kind: 'missing' });
  }
  for (const value of [
    'lineup.example.invalid', 'http://lineup.example.invalid', 'https://',
    'https://lineup.example.invalid:70000', `${origin}/api/v1`, `${origin}/../`,
    `${origin}?`, `${origin}#`, 'https://user:placeholder@lineup.example.invalid',
    'https://lineup.example.invalid\\other.example.invalid',
  ]) {
    assert.deepEqual(validateApiOrigin(value), { kind: 'invalid' });
  }
  assert.deepEqual(validateApiOrigin(` ${origin}/ `), { kind: 'ready', origin });
  assert.deepEqual(validateApiOrigin('https://[::1]:8443'), {
    kind: 'ready', origin: 'https://[::1]:8443',
  });
});

test('probes the unversioned health path and disallows redirects', async () => {
  const result = await probeHealth(origin, async (url, options) => {
    assert.equal(url, `${origin}/health`);
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.headers.Accept, 'application/json');
    return { status: 200, json: async () => ({ status: 'ok' }) };
  });
  assert.deepEqual(result, { kind: 'healthy', status: 'ok' });
});

test('reports service errors, unexpected payloads and transport failures', async () => {
  assert.deepEqual(await probeHealth(origin, async () => ({ status: 503 })), {
    kind: 'unavailable', statusCode: 503,
  });
  for (const payload of [null, { status: 'down' }, { status: 'ok', extra: true }]) {
    assert.deepEqual(await probeHealth(origin, async () => ({
      status: 200, json: async () => payload,
    })), { kind: 'invalid-response' });
  }
  assert.deepEqual(await probeHealth(origin, async () => ({
    status: 200, json: async () => { throw new SyntaxError('invalid JSON'); },
  })), { kind: 'invalid-response' });
  assert.deepEqual(await probeHealth(origin, async () => {
    throw new TypeError('network failure');
  }), { kind: 'network-error' });
});

test('times out a stalled response body and aborts the request', async () => {
  let signal;
  const result = await probeHealth(origin, async (_url, options) => {
    signal = options.signal;
    return { status: 200, json: () => new Promise(() => {}) };
  }, 10);
  assert.deepEqual(result, { kind: 'timeout' });
  assert.equal(signal.aborted, true);
});

test('a retry starts with a fresh signal after a timed-out attempt', async () => {
  const signals = [];
  const request = async (_url, { signal }) => {
    signals.push(signal);
    if (signals.length === 1) return new Promise(() => {});
    return { status: 200, json: async () => ({ status: 'ok' }) };
  };
  assert.deepEqual(await probeHealth(origin, request, 10), { kind: 'timeout' });
  assert.deepEqual(await probeHealth(origin, request), { kind: 'healthy', status: 'ok' });
  assert.notEqual(signals[0], signals[1]);
  assert.equal(signals[0].aborted, true);
  assert.equal(signals[1].aborted, false);
});
