import type { ApiOrigin } from './config';

export type HealthResult =
  | { kind: 'healthy'; status: 'ok' }
  | { kind: 'unavailable'; statusCode: number }
  | { kind: 'invalid-response' | 'network-error' | 'timeout' };

type HealthRequest = (
  url: string,
  options: {
    signal: AbortSignal;
    redirect: 'error';
    credentials: 'omit';
    headers: Record<string, string>;
  },
) => Promise<{ status: number; json(): Promise<unknown> }>;

async function requestHealth(
  origin: ApiOrigin,
  request: HealthRequest,
  controller: AbortController,
): Promise<HealthResult> {
  try {
    const response = await request(`${origin}/health`, {
      headers: { Accept: 'application/json' },
      redirect: 'error',
      credentials: 'omit',
      signal: controller.signal,
    });
    if (response.status !== 200) {
      controller.abort();
      return { kind: 'unavailable', statusCode: response.status };
    }

    let payload: unknown;
    try {
      payload = await response.json();
    } catch (error) {
      return { kind: error instanceof SyntaxError ? 'invalid-response' : 'network-error' };
    }

    if (
      typeof payload === 'object' &&
      payload !== null &&
      'status' in payload &&
      payload.status === 'ok' &&
      Object.keys(payload).length === 1
    ) {
      return { kind: 'healthy', status: 'ok' };
    }
    return { kind: 'invalid-response' };
  } catch {
    return { kind: 'network-error' };
  }
}

export async function probeHealth(
  origin: ApiOrigin,
  request: HealthRequest,
  timeoutMs = 8000,
): Promise<HealthResult> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<HealthResult>((resolve) => {
    timer = setTimeout(() => {
      resolve({ kind: 'timeout' });
      controller.abort();
    }, timeoutMs);
  });

  try {
    return await Promise.race([requestHealth(origin, request, controller), timeout]);
  } finally {
    clearTimeout(timer);
  }
}
