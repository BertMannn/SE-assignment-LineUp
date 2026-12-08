import { authMessages, type Account, type AuthApi, type Credentials } from './authApi.ts';
import type { SessionStorage, StoredSession } from './sessionStorage.ts';

type Action = 'login' | 'register';
export type SessionState =
  | { kind: 'restoring' | 'signing-out' }
  | { kind: 'unauthenticated'; error?: string; notice?: string }
  | { kind: 'authenticating'; action: Action }
  | { kind: 'authenticated'; account: Account }
  | { kind: 'restore-error' | 'logout-error'; error: string };

type Clock = {
  now(): number;
  schedule(callback: () => void, delay: number): () => void;
};
const wallClock: Clock = {
  now: Date.now,
  schedule(callback, delay) {
    const timer = setTimeout(callback, delay);
    return () => clearTimeout(timer);
  },
};

const readError = 'Unable to read the saved session. Try again or remove the saved session.';
const writeError = 'Unable to save the session securely. Sign in again.';
const deleteError = 'Unable to remove the saved session. Retry before closing LineUp.';

export function navigationFor(state: SessionState): 'player' | 'venue_manager' | null {
  return state.kind === 'authenticated' ? state.account.role : null;
}

export function credentialsError(action: Action, credentials: Credentials): string | undefined {
  if (!credentials.email) return 'Enter your email address.';
  const length = Array.from(credentials.password).length;
  if (action === 'register' && (length < 15 || length > 128)) {
    return 'Enter a password of 15 to 128 characters.';
  }
  if (length < 1 || length > 128) return 'Enter a password of 1 to 128 characters.';
}

export class SessionController {
  private state: SessionState = { kind: 'restoring' };
  private listeners = new Set<() => void>();
  private operation: AbortController | null = null;
  private storageTail = Promise.resolve();
  private cancelTimer: (() => void) | undefined;
  private writing: AbortController | undefined;
  private deletionFailed = false;
  private readonly api: AuthApi;
  private readonly storage: SessionStorage;
  private readonly clock: Clock;

  constructor(api: AuthApi, storage: SessionStorage, clock: Clock = wallClock) {
    this.api = api;
    this.storage = storage;
    this.clock = clock;
  }

  getSnapshot = (): SessionState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private update(state: SessionState) {
    this.state = state;
    for (const listener of this.listeners) listener();
  }

  private enqueue<T>(action: () => Promise<T>): Promise<T> {
    const next = this.storageTail.then(action);
    this.storageTail = next.then(() => {}, () => {});
    return next;
  }

  private clearStorage(): Promise<void> {
    return this.enqueue(async () => {
      try {
        await this.storage.clear();
        this.deletionFailed = false;
      } catch {
        this.deletionFailed = true;
        throw new Error('Secure session removal failed');
      }
    });
  }

  private cancel() {
    this.cancelTimer?.();
    this.cancelTimer = undefined;
    this.operation?.abort();
    this.operation = null;
  }

  private begin(state: SessionState): AbortController {
    this.cancel();
    const operation = new AbortController();
    this.operation = operation;
    this.update(state);
    return operation;
  }

  private finish(operation: AbortController, state: SessionState) {
    if (this.operation !== operation) return;
    this.operation = null;
    this.update(state);
  }

  private isCurrent(operation: AbortController): boolean {
    return this.operation === operation;
  }

  private authenticate(operation: AbortController, account: Account, stored: StoredSession) {
    if (!this.isCurrent(operation)) return;
    // The local deadline schedules a server check. A clock mismatch must not spin.
    const remaining = stored.expiresAt - this.clock.now();
    const delay = remaining > 0 ? Math.min(remaining, 3_600_000) : 30_000;
    const state: SessionState = { kind: 'authenticated', account };
    this.cancelTimer = this.clock.schedule(() => {
      if (this.state === state) void this.restore();
    }, delay);
    this.finish(operation, state);
  }

  async restore(): Promise<void> {
    if (this.operation || this.state.kind === 'logout-error') return;
    const operation = this.begin({ kind: 'restoring' });
    let stored: StoredSession | null;
    try {
      stored = await this.enqueue(() => this.deletionFailed
        ? Promise.reject(new Error('Secure session removal failed'))
        : this.storage.read());
    } catch {
      this.finish(operation, this.deletionFailed
        ? { kind: 'logout-error', error: deleteError }
        : { kind: 'restore-error', error: readError });
      return;
    }
    if (!this.isCurrent(operation)) return;
    if (!stored) {
      this.finish(operation, { kind: 'unauthenticated' });
      return;
    }
    const result = await this.api.me(stored.token, operation.signal);
    if (!this.isCurrent(operation)) return;
    if (result.ok) {
      this.authenticate(operation, result.data, stored);
    } else if (result.reason === 'invalid-session') {
      await this.remove(operation, authMessages['invalid-session']);
    } else {
      this.finish(operation, { kind: 'restore-error', error: authMessages[result.reason] });
    }
  }

  foreground() {
    if (this.state.kind === 'authenticated') void this.restore();
  }

  async submit(action: Action, credentials: Credentials): Promise<boolean> {
    if (this.operation || this.state.kind !== 'unauthenticated') return false;
    const error = credentialsError(action, credentials);
    if (error) {
      this.update({ kind: 'unauthenticated', error });
      return false;
    }
    const operation = this.begin({ kind: 'authenticating', action });
    if (action === 'register') {
      const result = await this.api.register(credentials, operation.signal);
      if (this.operation !== operation) return false;
      this.finish(operation, result.ok
        ? { kind: 'unauthenticated', notice: 'Account created. Sign in to continue.' }
        : { kind: 'unauthenticated', error: authMessages[result.reason] });
      return result.ok;
    }

    const result = await this.api.login(credentials, operation.signal);
    if (this.operation !== operation) return false;
    if (!result.ok) {
      this.finish(operation, { kind: 'unauthenticated', error: authMessages[result.reason] });
      return false;
    }

    const stored = {
      token: result.data.access_token,
      expiresAt: this.clock.now() + result.data.expires_in * 1000,
    };
    try {
      this.writing = operation;
      await this.enqueue(async () => {
        if (this.operation === operation) await this.storage.write(stored);
      });
    } catch {
      if (this.operation === operation) await this.remove(operation, writeError);
      return false;
    } finally {
      if (this.writing === operation) this.writing = undefined;
    }
    if (this.operation !== operation) return false;
    this.authenticate(operation, result.data.account, stored);
    return true;
  }

  private async remove(operation: AbortController, error?: string) {
    try {
      await this.clearStorage();
      this.finish(operation, { kind: 'unauthenticated', error });
    } catch {
      this.finish(operation, { kind: 'logout-error', error: deleteError });
    }
  }

  async logout(): Promise<void> {
    if (this.state.kind === 'signing-out') return;
    const operation = this.begin({ kind: 'signing-out' });
    await this.remove(operation);
  }

  clearFormFeedback() {
    if (this.state.kind === 'unauthenticated') this.update({ kind: 'unauthenticated' });
  }

  stop() {
    const writing = this.operation !== null && this.writing === this.operation;
    this.cancel();
    if (this.state.kind !== 'logout-error') this.update({ kind: 'restoring' });
    if (writing) {
      // Native writes cannot be aborted, so queue removal before a later restore.
      void this.clearStorage().catch(() => {});
    }
  }
}
