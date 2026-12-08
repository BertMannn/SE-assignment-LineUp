import { validateApiOrigin } from './config.ts';

export type Account = {
  id: string;
  email: string;
  role: 'player' | 'venue_manager';
  authorized_venue_id: string | null;
};

export type LoginSession = {
  access_token: string;
  token_type: 'Bearer';
  expires_in: 3600;
  account: Account;
};

export type Credentials = { email: string; password: string };
export type AuthFailure =
  | 'configuration' | 'invalid-credentials' | 'duplicate-email' | 'validation'
  | 'invalid-session' | 'unavailable' | 'network' | 'timeout' | 'unexpected' | 'cancelled';
export type AuthResult<T> = { ok: true; data: T } | { ok: false; reason: AuthFailure };

type RequestOptions = {
  method: 'GET' | 'POST';
  headers: Record<string, string>;
  body?: string;
  signal: AbortSignal;
  redirect: 'error';
  credentials: 'omit';
};
type Request = (url: string, options: RequestOptions) => Promise<{
  status: number;
  redirected?: boolean;
  url?: string;
  json(): Promise<unknown>;
}>;

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const jwt = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
export function isAccessToken(value: unknown): value is string {
  return typeof value === 'string' && jwt.test(value);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function hasKeys(value: Record<string, unknown>, ...keys: string[]): boolean {
  return Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));
}

function isAccount(value: unknown): value is Account {
  return isObject(value) && hasKeys(value, 'id', 'email', 'role', 'authorized_venue_id') &&
    typeof value.id === 'string' && uuid.test(value.id) &&
    typeof value.email === 'string' && value.email.length > 0 &&
    ((value.role === 'player' && value.authorized_venue_id === null) ||
      (value.role === 'venue_manager' && typeof value.authorized_venue_id === 'string' &&
        uuid.test(value.authorized_venue_id)));
}

function isPlayer(value: unknown): value is Account {
  return isAccount(value) && value.role === 'player';
}

function isSession(value: unknown): value is LoginSession {
  return isObject(value) && hasKeys(value, 'access_token', 'token_type', 'expires_in', 'account') &&
    isAccessToken(value.access_token) && value.token_type === 'Bearer' &&
    value.expires_in === 3600 && isAccount(value.account);
}

type Operation = 'register' | 'login' | 'me';
const paths = {
  register: '/api/v1/auth/register',
  login: '/api/v1/auth/login',
  me: '/api/v1/me',
} as const;

function errorReason(operation: Operation, status: number, payload: unknown): AuthFailure {
  if (!isObject(payload) || !isObject(payload.error) ||
      typeof payload.error.message !== 'string') return 'unexpected';
  const { code } = payload.error;
  if (status === 503 && code === 'TEMPORARILY_UNAVAILABLE') return 'unavailable';
  if (status === 422 && code === 'VALIDATION_ERROR') return 'validation';
  if (operation === 'register' && status === 409 && code === 'EMAIL_ALREADY_REGISTERED') {
    return 'duplicate-email';
  }
  if (operation === 'login' && status === 401 && code === 'INVALID_CREDENTIALS') {
    return 'invalid-credentials';
  }
  if (operation === 'me' && status === 401 && (code === 'AUTH_REQUIRED' || code === 'INVALID_TOKEN')) {
    return 'invalid-session';
  }
  return 'unexpected';
}

export function createAuthApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const config = validateApiOrigin(origin);

  async function send<T>(
    operation: Operation, input: Credentials | string, accepts: (data: unknown) => data is T,
    signal?: AbortSignal,
  ): Promise<AuthResult<T>> {
    if (config.kind !== 'ready') return { ok: false, reason: 'configuration' };
    if (signal?.aborted) return { ok: false, reason: 'cancelled' };

    const url = config.origin + paths[operation];
    const controller = new AbortController();
    const options: RequestOptions = {
      method: 'GET', headers: { Accept: 'application/json' },
      signal: controller.signal, redirect: 'error', credentials: 'omit',
    };
    if (typeof input === 'string') {
      if (!isAccessToken(input)) return { ok: false, reason: 'unexpected' };
      options.headers.Authorization = 'Bearer ' + input;
    } else {
      options.method = 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify({ email: input.email, password: input.password });
    }

    let cancel = () => {};
    let timer: ReturnType<typeof setTimeout> | undefined;
    const interrupted = new Promise<AuthResult<T>>((resolve) => {
      cancel = () => {
        resolve({ ok: false, reason: 'cancelled' });
        controller.abort();
      };
      signal?.addEventListener('abort', cancel, { once: true });
      timer = setTimeout(() => {
        resolve({ ok: false, reason: 'timeout' });
        controller.abort();
      }, timeoutMs);
    });

    async function readResponse(): Promise<AuthResult<T>> {
      try {
        const response = await fetch(url, options);
        if (response.redirected || (response.url && response.url !== url) ||
            (response.status >= 300 && response.status < 400)) {
          controller.abort();
          return { ok: false, reason: 'unexpected' };
        }
        const payload = await response.json();
        if (response.status !== (operation === 'register' ? 201 : 200)) {
          return { ok: false, reason: errorReason(operation, response.status, payload) };
        }
        if (isObject(payload) && hasKeys(payload, 'data') && accepts(payload.data)) {
          return { ok: true, data: payload.data };
        }
        return { ok: false, reason: 'unexpected' };
      } catch (error) {
        return { ok: false, reason: error instanceof SyntaxError ? 'unexpected' : 'network' };
      }
    }

    try {
      return await Promise.race([readResponse(), interrupted]);
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
    }
  }

  return {
    register: (input: Credentials, signal?: AbortSignal) => send('register', input, isPlayer, signal),
    login: (input: Credentials, signal?: AbortSignal) => send('login', input, isSession, signal),
    me: (token: string, signal?: AbortSignal) => send('me', token, isAccount, signal),
  };
}

export type AuthApi = ReturnType<typeof createAuthApi>;

export const authMessages: Record<AuthFailure, string> = {
  configuration: 'Set an HTTPS backend address to continue.',
  'invalid-credentials': 'Email or password is incorrect.',
  'duplicate-email': 'An account already uses this email address.',
  validation: 'Check the email address and password and try again.',
  'invalid-session': 'Your session has ended. Sign in again.',
  unavailable: 'The service is temporarily unavailable. Try again shortly.',
  network: 'Unable to reach the backend over HTTPS. Check your connection and try again.',
  timeout: 'The backend did not respond in time. Try again.',
  unexpected: 'The backend returned an unexpected response. Try again.',
  cancelled: 'The request was cancelled.',
};
