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
  method: 'GET' | 'POST' | 'PUT';
  headers: Record<string, string>;
  body?: string;
  signal: AbortSignal;
  redirect: 'error';
  credentials: 'omit';
};
export type Request = (url: string, options: RequestOptions) => Promise<{
  status: number;
  redirected?: boolean;
  url?: string;
  headers?: Pick<Headers, 'get'>;
  json(): Promise<unknown>;
}>;

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
export function isUuid(value: unknown): value is string {
  return typeof value === 'string' && uuid.test(value);
}
const jwt = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
export function isAccessToken(value: unknown): value is string {
  return typeof value === 'string' && jwt.test(value);
}

export function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function hasKeys(value: Record<string, unknown>, ...keys: string[]): boolean {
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

type TransportFailure = 'configuration' | 'cancelled' | 'timeout' | 'unexpected' | 'network';
export type ApiResult<T, E extends string> =
  | { ok: true; data: T }
  | { ok: false; reason: E | TransportFailure; fields?: string[] };

export function createApiTransport(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const config = validateApiOrigin(origin);

  return async function send<T, E extends string>(
    path: string, status: number | readonly number[],
    accepts: (data: unknown, response: Awaited<ReturnType<Request>>) => data is T,
    classify: (status: number, data: unknown) => { reason: E; fields?: string[] },
    { token, body, signal, method }: { token?: string; body?: object; signal?: AbortSignal; method?: 'PUT' },
  ): Promise<ApiResult<T, E>> {
    if (config.kind !== 'ready') return { ok: false, reason: 'configuration' };
    if (signal?.aborted) return { ok: false, reason: 'cancelled' };

    const url = config.origin + path;
    const controller = new AbortController();
    const options: RequestOptions = {
      method: 'GET', headers: { Accept: 'application/json' },
      signal: controller.signal, redirect: 'error', credentials: 'omit',
    };
    if (token !== undefined) {
      if (!isAccessToken(token)) return { ok: false, reason: 'unexpected' };
      options.headers.Authorization = 'Bearer ' + token;
    }
    if (body !== undefined) {
      options.method = method ?? 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }

    let cancel = () => {};
    let timer: ReturnType<typeof setTimeout> | undefined;
    const interrupted = new Promise<ApiResult<T, E>>((resolve) => {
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

    async function readResponse(): Promise<ApiResult<T, E>> {
      try {
        const response = await fetch(url, options);
        if (response.redirected || (response.url && response.url !== url) ||
            (response.status >= 300 && response.status < 400)) {
          controller.abort();
          return { ok: false, reason: 'unexpected' };
        }
        if (typeof status === 'number' ? response.status !== status : !status.includes(response.status)) {
          if (response.status === 401) {
            const failure = classify(response.status, undefined);
            if (failure.reason === 'invalid-session') return { ok: false, ...failure };
          }
          const payload = await response.json();
          return { ok: false, ...classify(response.status, payload) };
        }
        const payload = await response.json();
        if (isObject(payload) && hasKeys(payload, 'data') && accepts(payload.data, response)) {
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
  };
}

export function createAuthApi(origin: string | undefined, fetch: Request, timeoutMs = 8000) {
  const send = createApiTransport(origin, fetch, timeoutMs);
  function auth<T>(operation: Operation, input: Credentials | string, accepts: (value: unknown) => value is T,
                   signal?: AbortSignal): Promise<AuthResult<T>> {
    const options = typeof input === 'string' ? { token: input, signal }
      : { body: { email: input.email, password: input.password }, signal };
    return send(paths[operation], operation === 'register' ? 201 : 200, accepts,
      (status, payload) => ({ reason: errorReason(operation, status, payload) }), options);
  }

  return {
    register: (input: Credentials, signal?: AbortSignal) => auth('register', input, isPlayer, signal),
    login: (input: Credentials, signal?: AbortSignal) => auth('login', input, isSession, signal),
    me: (token: string, signal?: AbortSignal) => auth('me', token, isAccount, signal),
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
