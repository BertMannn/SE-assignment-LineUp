import { authMessages, type Account, type AuthApi, type Credentials } from './authApi.ts';
import { DiscoveryController } from './discovery.ts';
import type { DiscoveryApi, DiscoveryResult } from './discoveryApi.ts';
import type { Notification, NotificationsApi } from './notificationsApi.ts';
import type { SessionStorage, StoredSession } from './sessionStorage.ts';
import type { Activity, Facilities, PublicationApi, PublicationInput, PublicationResult } from './publicationApi.ts';
import type { Activity as PublicActivity } from './activityApi.ts';
import { emptyPublicationEditor, failedPublicationEditor, type PublicationEditor } from './publicationForm.ts';
import { PaymentMethodsController } from './paymentMethods.ts';
import type { MethodResult, PaymentMethodsApi } from './paymentMethodsApi.ts';
import type { EnrollmentController } from './enrollments.ts';
import type { EnrollmentApi, EnrollmentResult } from './enrollmentApi.ts';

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

function managerAuthorityFor(account: Account) {
  const { id, authorized_venue_id: venueId } = account;
  if (account.role === 'venue_manager' && venueId) return { venueId, key: `${id}:${venueId}` };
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
  private activeSession: StoredSession | undefined;
  private venueRequest: AbortController | undefined;
  private publicationRequest: AbortController | undefined;
  private editor: { key: string; value: PublicationEditor } | undefined;
  private lastPublication: { key: string; activity: Activity } | undefined;
  private facilities: Facilities | undefined;
  private authorityRechecked: string | undefined;
  private uncertain = new Set<string>();
  private readonly api: AuthApi;
  private readonly storage: SessionStorage;
  private readonly clock: Clock;
  private readonly publicationApi?: PublicationApi;
  private readonly discoveryApi?: DiscoveryApi;
  readonly discovery = new DiscoveryController();
  private discoveryAuthorityRechecked?: string;
  readonly paymentMethods = new PaymentMethodsController();
  private methodsAuthorityRechecked?: string;
  private readonly methodsApi?: PaymentMethodsApi;
  private readonly enrollment?: { controller: EnrollmentController; api: EnrollmentApi };
  private readonly notificationsApi?: NotificationsApi;
  private enrollmentAuthorityRechecked?: string;

  constructor(api: AuthApi, storage: SessionStorage, clock: Clock = wallClock, publicationApi?: PublicationApi,
              discoveryApi?: DiscoveryApi, methodsApi?: PaymentMethodsApi,
              enrollment?: { controller: EnrollmentController; api: EnrollmentApi },
              notificationsApi?: NotificationsApi) {
    this.api = api;
    this.storage = storage;
    this.clock = clock;
    this.publicationApi = publicationApi;
    this.discoveryApi = discoveryApi;
    this.methodsApi = methodsApi;
    this.enrollment = enrollment;
    this.notificationsApi = notificationsApi;
  }

  getSnapshot = (): SessionState => this.state;

  loadNotifications = (signal: AbortSignal): Promise<DiscoveryResult<Notification[]>> => {
    const state = this.state;
    const stored = this.activeSession;
    const api = this.notificationsApi;
    if (state.kind !== 'authenticated' || state.account.role !== 'player' || !stored || !api) {
      return Promise.resolve({ ok: false, reason: 'cancelled' });
    }
    return this.discover(state, signal, () => api.list(stored.token, signal));
  };

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private update(state: SessionState) {
    this.state = state;
    this.updateDiscoveryAccess(state);
    this.updateMethodsAccess(state);
    this.updateEnrollmentAccess(state);
    this.notify();
  }

  private updateEnrollmentAccess(state: SessionState) {
    const feature = this.enrollment;
    if (!feature) return;
    const stored = this.activeSession;
    if (state.kind !== 'authenticated' || state.account.role !== 'player' || !stored) {
      const retain = state.kind === 'restoring' || state.kind === 'restore-error';
      if (!retain) this.enrollmentAuthorityRechecked = undefined;
      feature.controller.setAccess(undefined, retain);
      return;
    }
    if (this.enrollmentAuthorityRechecked !== state.account.id) this.enrollmentAuthorityRechecked = undefined;
    const { api } = feature;
    const request = async <T>(signal: AbortSignal, send: () => Promise<EnrollmentResult<T>>): Promise<EnrollmentResult<T>> => {
      if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
      const result = await send();
      if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
      if (result.ok) {
        this.enrollmentAuthorityRechecked = undefined;
      } else if (result.reason === 'invalid-session') {
        const operation = this.begin({ kind: 'signing-out' });
        await this.remove(operation, authMessages['invalid-session']);
      } else if (result.reason === 'ROLE_FORBIDDEN') {
        feature.controller.setAccess(undefined);
        if (this.enrollmentAuthorityRechecked !== state.account.id) {
          this.enrollmentAuthorityRechecked = state.account.id;
          void this.restore();
        }
      }
      return result;
    };
    feature.controller.setAccess({
      owner: state.account.id,
      list: signal => request(signal, () => api.list(stored.token, signal)),
      detail: (id, signal) => request(signal, () => api.detail(stored.token, id, signal)),
      join: (intent, signal) => request(signal, () => api.join(stored.token, intent, signal)),
      cancel: (id, signal) => request(signal, () => api.cancel(stored.token, id, signal)),
    });
  }

  private updateMethodsAccess(state: SessionState) {
    const api = this.methodsApi;
    const stored = this.activeSession;
    if (state.kind !== 'authenticated' || state.account.role !== 'player' || !api || !stored) {
      const retain = state.kind === 'restoring' || state.kind === 'restore-error';
      if (!retain) this.methodsAuthorityRechecked = undefined;
      this.paymentMethods.setAccess(undefined, retain);
      return;
    }
    if (this.methodsAuthorityRechecked !== state.account.id) this.methodsAuthorityRechecked = undefined;
    this.paymentMethods.setAccess({
      accountId: state.account.id,
      list: signal => this.requestMethods(state, signal, () => api.list(stored.token, signal)),
      register: signal => this.requestMethods(state, signal, () => api.register(stored.token, signal)),
    });
  }

  private async requestMethods<T>(state: Extract<SessionState, { kind: 'authenticated' }>, signal: AbortSignal,
                                  send: () => Promise<MethodResult<T>>): Promise<MethodResult<T>> {
    if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
    const result = await send();
    if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
    if (result.ok) {
      this.methodsAuthorityRechecked = undefined;
    } else if (result.reason === 'invalid-session') {
      const operation = this.begin({ kind: 'signing-out' });
      await this.remove(operation, authMessages['invalid-session']);
    } else if (result.reason === 'role-forbidden') {
      this.paymentMethods.clearProtectedData();
      if (this.methodsAuthorityRechecked !== state.account.id) {
        this.methodsAuthorityRechecked = state.account.id;
        void this.restore();
      }
    }
    return result;
  }

  private updateDiscoveryAccess(state: SessionState) {
    const api = this.discoveryApi;
    const stored = this.activeSession;
    if (state.kind !== 'authenticated' || state.account.role !== 'player' || !api || !stored) {
      const retain = state.kind === 'restoring' || state.kind === 'restore-error';
      if (!retain) this.discoveryAuthorityRechecked = undefined;
      this.discovery.setAccess(undefined, retain);
      return;
    }
    if (this.discoveryAuthorityRechecked !== state.account.id) this.discoveryAuthorityRechecked = undefined;
    this.discovery.setAccess({
      accountId: state.account.id,
      list: (filters, signal) => this.discover(state, signal, () => api.list(stored.token, filters, signal)),
      detail: (id, signal) => this.discover(state, signal, () => api.detail(stored.token, id, signal)),
    });
  }

  private async discover<T>(state: Extract<SessionState, { kind: 'authenticated' }>, signal: AbortSignal,
                            send: () => Promise<DiscoveryResult<T>>): Promise<DiscoveryResult<T>> {
    if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
    const result = await send();
    if (this.state !== state || signal.aborted) return { ok: false, reason: 'cancelled' };
    if (result.ok) {
      this.discoveryAuthorityRechecked = undefined;
    } else if (result.reason === 'invalid-session') {
      const operation = this.begin({ kind: 'signing-out' });
      await this.remove(operation, authMessages['invalid-session']);
    } else if (result.reason === 'role-forbidden' && this.discoveryAuthorityRechecked !== state.account.id) {
      this.discoveryAuthorityRechecked = state.account.id;
      void this.restore();
    }
    return result;
  }

  private notify() {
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
    this.activeSession = undefined;
    this.facilities = undefined;
    this.venueRequest?.abort();
    this.venueRequest = undefined;
    if (this.publicationRequest) {
      const authority = this.managerAuthority();
      if (authority) this.uncertain.add(authority.key);
      if (this.editor?.value.phase === 'review') {
        this.editor.value = { ...this.editor.value, phase: 'form', review: undefined };
      }
      this.publicationRequest.abort();
      this.publicationRequest = undefined;
    }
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
    if (this.editor?.key !== managerAuthorityFor(account)?.key) this.discardPublication();
    this.activeSession = stored;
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
      this.discardPublication();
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

  private managerAuthority() {
    if (this.state.kind === 'authenticated') return managerAuthorityFor(this.state.account);
  }

  getPublicationFacilities = (): Facilities | undefined => this.facilities;

  getPublicationEditor = (): PublicationEditor | undefined => {
    const editor = this.editor;
    return this.facilities && editor?.key === this.managerAuthority()?.key ? editor?.value : undefined;
  };

  changePublicationEditor(snapshot: SessionState, edit: (editor: PublicationEditor) => PublicationEditor) {
    if (this.state !== snapshot || !this.editor || !this.getPublicationEditor()) return;
    this.editor.value = edit(this.editor.value);
    this.notify();
  }

  private discardPublication() {
    this.editor = undefined;
    this.lastPublication = undefined;
    this.uncertain.clear();
  }

  hasUncertainPublication = (): boolean => {
    const authority = this.managerAuthority();
    return this.facilities !== undefined && authority !== undefined && this.uncertain.has(authority.key);
  };

  acknowledgePublicationCheck(snapshot: SessionState) {
    if (this.state !== snapshot || !this.hasUncertainPublication()) return;
    const authority = this.managerAuthority();
    if (authority) this.uncertain.delete(authority.key);
    this.notify();
  }

  publicationReceipt = (): Activity | undefined => {
    const receipt = this.lastPublication;
    return this.facilities && receipt && receipt.key === this.managerAuthority()?.key ? receipt.activity : undefined;
  };

  dismissPublicationReceipt(snapshot: SessionState) {
    if (this.state !== snapshot || !this.publicationReceipt()) return;
    this.lastPublication = undefined;
    this.notify();
  }

  private async publicationAuthFailure(reason: string, key: string) {
    if (reason === 'invalid-session') {
      const operation = this.begin({ kind: 'signing-out' });
      await this.remove(operation, authMessages['invalid-session']);
    } else if (['role-forbidden', 'venue-unavailable', 'assignment-changed'].includes(reason)) {
      this.facilities = undefined;
      this.discardPublication();
      this.notify();
      if (this.authorityRechecked !== key) {
        this.authorityRechecked = key;
        await this.restore();
      }
    }
  }

  async loadVenue(): Promise<PublicationResult<Facilities>> {
    const authority = this.managerAuthority();
    if (!authority || !this.activeSession || !this.publicationApi) return { ok: false, reason: 'role-forbidden' };
    const snapshot = this.state;
    this.facilities = undefined;
    this.venueRequest?.abort();
    const request = new AbortController();
    this.venueRequest = request;
    this.notify();
    const result = await this.publicationApi.venue(this.activeSession.token, request.signal);
    if (this.state !== snapshot || this.venueRequest !== request) return { ok: false, reason: 'cancelled' };
    this.venueRequest = undefined;
    if (result.ok && result.data.venue.id === authority.venueId) {
      const selectedCourt = this.editor?.value.draft.court_id;
      const reviewedCourt = this.editor?.value.review?.court_id;
      const publishedCourt = this.lastPublication?.activity.court.id;
      const relevantCourts = [selectedCourt, reviewedCourt, publishedCourt];
      if (relevantCourts.some(id => id && !result.data.courts.some(court => court.id === id))) {
        this.discardPublication();
      }
      this.editor ??= { key: authority.key, value: emptyPublicationEditor() };
      this.facilities = result.data;
      this.authorityRechecked = undefined;
      this.notify();
      return result;
    }
    const reason = result.ok ? 'assignment-changed' : result.reason;
    await this.publicationAuthFailure(reason, authority.key);
    return { ok: false, reason };
  }

  async loadVenueActivities(signal: AbortSignal): Promise<PublicationResult<PublicActivity[]>> {
    const snapshot = this.state;
    const authority = this.managerAuthority();
    if (signal.aborted) return { ok: false, reason: 'cancelled' };
    if (!authority || !this.activeSession || !this.publicationApi) return { ok: false, reason: 'role-forbidden' };
    const result = await this.publicationApi.activities(this.activeSession.token, signal);
    if (this.state !== snapshot || signal.aborted) return { ok: false, reason: 'cancelled' };
    if (result.ok && result.data.every(activity => activity.venue.id === authority.venueId)) return result;
    const reason = result.ok ? 'assignment-changed' : result.reason;
    await this.publicationAuthFailure(reason, authority.key);
    return { ok: false, reason };
  }

  async publishActivity(input: PublicationInput): Promise<PublicationResult<Activity>> {
    const authority = this.managerAuthority();
    if (!authority || !this.activeSession || !this.publicationApi) return { ok: false, reason: 'role-forbidden' };
    if (this.publicationRequest) return { ok: false, reason: 'busy' };
    if (this.uncertain.has(authority.key)) return { ok: false, reason: 'uncertain' };
    if (!this.facilities?.courts.some(court => court.id === input.court_id)) {
      return { ok: false, reason: 'court-not-found' };
    }
    const snapshot = this.state;
    const request = new AbortController();
    this.publicationRequest = request;
    const result = await this.publicationApi.publish(this.activeSession.token, input, authority.venueId, request.signal);
    if (this.state !== snapshot || this.publicationRequest !== request) return { ok: false, reason: 'cancelled' };
    this.publicationRequest = undefined;
    if (result.ok) {
      this.lastPublication = { key: authority.key, activity: result.data };
      this.editor = { key: authority.key, value: emptyPublicationEditor() };
      this.notify();
    } else {
      if (result.reason === 'uncertain' || result.reason === 'unavailable') this.uncertain.add(authority.key);
      if (result.reason === 'court-not-found') {
        this.facilities = undefined;
        this.discardPublication();
        this.notify();
      } else if (result.reason !== 'invalid-session' && result.reason !== 'role-forbidden' &&
                 result.reason !== 'venue-unavailable') {
        this.changePublicationEditor(snapshot, editor => failedPublicationEditor(editor, result));
      }
      await this.publicationAuthFailure(result.reason, authority.key);
    }
    return result;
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
    this.discardPublication();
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
    this.discardPublication();
    this.discoveryAuthorityRechecked = undefined;
    this.discovery.setAccess(undefined);
    this.methodsAuthorityRechecked = undefined;
    this.paymentMethods.setAccess(undefined);
    this.enrollment?.controller.setAccess(undefined);
    if (this.state.kind !== 'logout-error') this.update({ kind: 'restoring' });
    if (writing) {
      // Native writes cannot be aborted, so queue removal before a later restore.
      void this.clearStorage().catch(() => {});
    }
  }
}
