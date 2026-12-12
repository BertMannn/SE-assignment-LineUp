import type { Activity } from './activityApi.ts';
import { isJoinIntent, type Enrollment, type EnrollmentFailure, type EnrollmentResult, type JoinIntent } from './enrollmentApi.ts';
import type { EnrollmentStorage } from './enrollmentStorage.ts';
import type { MethodsView } from './paymentMethods.ts';

type Access = {
  owner: string;
  join(intent: JoinIntent, signal: AbortSignal): Promise<EnrollmentResult<Enrollment>>;
  list(signal: AbortSignal): Promise<EnrollmentResult<Enrollment[]>>;
  detail(id: string, signal: AbortSignal): Promise<EnrollmentResult<Enrollment>>;
  cancel(id: string, signal: AbortSignal): Promise<EnrollmentResult<Enrollment>>;
};
type Timer = (delay: number, run: () => void) => () => void;
export type EnrollmentView = {
  intents?: JoinIntent[];
  busy: boolean;
  joinError?: { activityId?: string; text: string };
  detailId?: string;
  rows?: Enrollment[];
  loading: boolean;
  error?: string;
  confirmingCancellation?: string;
  cancelling?: string;
  cancellationFeedback?: { text: string; uncertain?: boolean };
};

const initialView = (): EnrollmentView => ({ busy: false, loading: false });
const storageError = 'Unable to access saved join requests. Retry before joining.';
const uncertain = 'The join outcome is unknown. Check the original request or retry it with the same payment method.';
const uncertainCancellation = 'Cancellation may have been accepted. Check the current enrollment before retrying.';
const cancellationRejections: Partial<Record<EnrollmentFailure, string>> = {
  CANCELLATION_DEADLINE_PASSED: 'The cancellation deadline has passed.',
  ACTIVITY_PAYMENT_PROCESSING: 'Cancellation is unavailable during initial payment processing.',
  ENROLLMENT_NOT_CANCELLABLE: 'This enrollment can no longer be cancelled.',
  ENROLLMENT_NOT_FOUND: 'This enrollment is unavailable.',
  VALIDATION_ERROR: 'The cancellation request was invalid.',
  MALFORMED_JSON: 'The cancellation request was invalid.',
};
const knownRejections = new Set<EnrollmentFailure>([
  'ACTIVITY_NOT_FOUND', 'PAYMENT_METHOD_NOT_FOUND', 'ENROLLMENT_ID_CONFLICT', 'ALREADY_ENROLLED', 'ACTIVITY_FULL',
  'ENROLLMENT_CLOSED', 'ACTIVITY_PAYMENT_PROCESSING', 'ACTIVITY_CANCELLED', 'VALIDATION_ERROR', 'MALFORMED_JSON',
]);
const refreshActivity = new Set<EnrollmentFailure>([
  'ACTIVITY_NOT_FOUND', 'ALREADY_ENROLLED', 'ACTIVITY_FULL', 'ENROLLMENT_CLOSED',
  'ACTIVITY_PAYMENT_PROCESSING', 'ACTIVITY_CANCELLED',
]);
const messages: Partial<Record<EnrollmentFailure, string>> = {
  ACTIVITY_NOT_FOUND: 'This activity could not be found.',
  PAYMENT_METHOD_NOT_FOUND: 'The selected method is unavailable. Refresh your payment methods.',
  ENROLLMENT_NOT_FOUND: 'This enrollment could not be found.',
  ENROLLMENT_ID_CONFLICT: 'This join identity is already in use.',
  ALREADY_ENROLLED: 'You already hold a place. Check My Games.',
  ACTIVITY_FULL: 'This activity is full.',
  ENROLLMENT_CLOSED: 'Enrollment is closed.',
  ACTIVITY_PAYMENT_PROCESSING: 'This activity is processing its initial payments.',
  ACTIVITY_CANCELLED: 'This activity has been cancelled.',
  VALIDATION_ERROR: 'Check the enrollment details and try again.',
  MALFORMED_JSON: 'The enrollment request was invalid.',
};

export function selectedJoinMethod(activity: Activity, methods: MethodsView | null): string | undefined {
  if (activity.enrollment_availability !== 'available' ||
      (activity.confirmation_status !== 'pending' && activity.confirmation_status !== 'confirmed')) return;
  if (methods?.phase === 'idle' && methods.methods?.some(method => method.id === methods.selected)) return methods.selected;
}

export function shouldPoll(row: Enrollment): boolean {
  return row.payment.adjustment?.status !== 'needs_attention' && (row.payment.status === 'processing' ||
    row.payment.status === 'successful' && row.participation_status === 'holding_place' &&
    row.activity.confirmation_status === 'payment_processing');
}

export function canRequestCancellation(view: EnrollmentView): boolean {
  return Boolean(view.detailId && !view.cancelling && !view.loading && !view.error &&
    view.rows?.some(row => row.id === view.detailId && row.cancellation_allowed));
}

export class EnrollmentController {
  private access?: Access;
  private owner?: string;
  private visible = false;
  private foreground = false;
  private view = initialView();
  private statusRequest?: AbortController;
  private joinRequest?: AbortController;
  private cancellationRequest?: AbortController;
  private cancelTimer?: () => void;
  private failures = 0;
  private listeners = new Set<() => void>();
  private readonly storage: EnrollmentStorage;
  private readonly uuid: () => string;
  private readonly timer: Timer;

  constructor(storage: EnrollmentStorage, uuid: () => string, timer: Timer = (delay, run) => {
    const handle = setTimeout(run, delay);
    return () => clearTimeout(handle);
  }) {
    this.storage = storage;
    this.uuid = uuid;
    this.timer = timer;
  }

  getSnapshot = () => this.view;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private update(patch: Partial<EnrollmentView>) {
    this.view = { ...this.view, ...patch };
    for (const listener of this.listeners) listener();
  }
  setAccess(access?: Access, retain = false) {
    this.cancelStatus();
    this.joinRequest?.abort();
    this.joinRequest = undefined;
    this.cancellationRequest?.abort();
    this.cancellationRequest = undefined;
    this.access = access;
    const sameOwner = access ? this.owner === access.owner : retain;
    const detailId = sameOwner ? this.view.detailId : undefined;
    const cancellationFeedback = detailId && (this.view.cancelling === detailId || this.view.cancellationFeedback?.uncertain)
      ? { text: uncertainCancellation, uncertain: true } : undefined;
    this.owner = access?.owner ?? (retain ? this.owner : undefined);
    this.view = initialView();
    this.update({ detailId, cancellationFeedback });
    if (access) {
      void this.loadIntents();
      if (this.visible && this.foreground) void this.refresh();
    }
  }
  async loadIntents() {
    const access = this.access;
    if (!access || this.view.busy || this.view.intents) return;
    try {
      const intents = await this.storage.read(access.owner);
      if (this.access === access && !this.view.busy && !this.view.intents) this.update({ intents, joinError: undefined });
    } catch {
      if (this.access === access && !this.view.intents) this.update({ joinError: { text: storageError } });
    }
  }
  setVisibility(visible: boolean, foreground: boolean) {
    if (this.visible === visible && this.foreground === foreground) return;
    this.visible = visible;
    this.foreground = foreground;
    if (!visible || !foreground) {
      this.cancelStatus();
      this.update({ loading: false, confirmingCancellation: undefined });
    } else {
      void this.refresh();
    }
  }
  open(id?: string) {
    this.cancelStatus();
    this.update({ detailId: id, rows: undefined, error: undefined, loading: false,
      confirmingCancellation: undefined, cancellationFeedback: undefined });
    void this.refresh();
  }
  private cancelStatus() {
    this.cancelTimer?.();
    this.cancelTimer = undefined;
    this.statusRequest?.abort();
    this.statusRequest = undefined;
    this.failures = 0;
  }
  async refresh(manual = true) {
    const access = this.access;
    if (!access || !this.visible || !this.foreground || this.statusRequest ||
        (this.view.cancelling && this.view.cancelling === this.view.detailId)) return;
    this.cancelTimer?.();
    if (manual) this.failures = 0;
    const request = new AbortController();
    this.statusRequest = request;
    const id = this.view.detailId;
    this.update({ loading: true, error: undefined });
    const result = id ? await access.detail(id, request.signal) : await access.list(request.signal);
    if (this.statusRequest !== request) return;
    this.statusRequest = undefined;
    if (result.ok) {
      const rows = Array.isArray(result.data) ? result.data : [result.data];
      const current = rows.find(row => row.id === id);
      this.failures = this.view.cancellationFeedback?.uncertain && current?.participation_status === 'holding_place'
        ? this.failures + 1 : 0;
      this.update({ loading: false, rows,
        confirmingCancellation: current?.cancellation_allowed ? this.view.confirmingCancellation : undefined,
        cancellationFeedback: this.view.cancellationFeedback?.uncertain && current &&
          current.participation_status !== 'holding_place' ? undefined : this.view.cancellationFeedback });
    } else {
      this.failures++;
      this.update({ loading: false, confirmingCancellation: undefined,
        ...(result.reason === 'ENROLLMENT_NOT_FOUND' ? { rows: undefined, cancellationFeedback: undefined } : {}),
        error: messages[result.reason] ?? 'Unable to refresh enrollments. Try again.' });
    }
    if ((this.view.rows?.some(shouldPoll) || this.view.cancellationFeedback?.uncertain) && this.failures < 5 &&
        (result.ok || !knownRejections.has(result.reason) && result.reason !== 'ENROLLMENT_NOT_FOUND' &&
          result.reason !== 'ROLE_FORBIDDEN' && result.reason !== 'invalid-session')) {
      this.cancelTimer = this.timer(Math.min(30_000, 3_000 * 2 ** this.failures), () => void this.refresh(false));
    }
  }
  requestCancellation() {
    if (this.access && this.visible && this.foreground && canRequestCancellation(this.view)) {
      this.update({ confirmingCancellation: this.view.detailId });
    }
  }
  dismissCancellation() {
    this.update({ confirmingCancellation: undefined });
  }
  async confirmCancellation(refreshDiscovery: () => void) {
    const access = this.access;
    const id = this.view.confirmingCancellation;
    if (!access || !id || id !== this.view.detailId || !this.visible || !this.foreground ||
        !canRequestCancellation(this.view)) return;
    const request = new AbortController();
    this.cancellationRequest = request;
    this.cancelStatus();
    this.update({ cancelling: id, confirmingCancellation: undefined, cancellationFeedback: undefined });
    const result = await access.cancel(id, request.signal);
    if (this.cancellationRequest !== request) return;
    this.cancellationRequest = undefined;
    this.cancelStatus();
    if (this.view.detailId === id) {
      if (result.ok) {
        this.update({ rows: [result.data], cancelling: undefined, loading: false });
      } else {
        const text = cancellationRejections[result.reason];
        this.update({ cancelling: undefined, loading: false, rows: undefined,
          cancellationFeedback: { text: text ?? uncertainCancellation, uncertain: !text } });
      }
    } else {
      this.update({ cancelling: undefined, loading: false });
    }
    refreshDiscovery();
    void this.refresh();
  }
  async join(activity: Activity, methods: MethodsView | null, stale: (method?: boolean) => void) {
    const methodId = selectedJoinMethod(activity, methods);
    if (!this.access || !this.foreground || !methodId || !this.view.intents || this.view.busy ||
        this.view.intents.some(intent => intent.activityId === activity.id)) return;
    try {
      const intent = { id: this.uuid(), activityId: activity.id, methodId };
      if (!isJoinIntent(intent)) throw new Error('Invalid enrollment identity');
      return await this.runJoin(intent, 'new', stale);
    } catch {
      this.update({ joinError: { activityId: activity.id, text: 'Unable to prepare the join request. Try again.' } });
    }
  }
  recover(intent: JoinIntent, retry: boolean, stale: (method?: boolean) => void) {
    if (!this.view.intents?.includes(intent)) return;
    return this.runJoin(intent, retry ? 'retry' : 'check', stale);
  }
  private async runJoin(intent: JoinIntent, action: 'new' | 'check' | 'retry', stale: (method?: boolean) => void) {
    const access = this.access;
    const intents = this.view.intents;
    if (!access || !intents || !this.foreground || this.view.busy) return;
    const request = new AbortController();
    this.joinRequest = request;
    const current = () => this.joinRequest === request;
    const feedback = (text: string) => this.update({ joinError: { activityId: intent.activityId, text } });
    this.update({ busy: true, joinError: undefined });
    try {
      if (action === 'new') {
        const next = [...intents, intent];
        await this.storage.write(access.owner, next);
        if (!current()) return;
        this.update({ intents: next });
      }
      if (!this.foreground) return;
      let result = action === 'new' ? await access.join(intent, request.signal) : await access.detail(intent.id, request.signal);
      if (!current()) return;
      if (!result.ok && result.reason === 'ENROLLMENT_NOT_FOUND' && action === 'retry' && this.foreground) {
        result = await access.join(intent, request.signal);
        if (!current()) return;
      }
      if (result.ok && (result.data.id !== intent.id || result.data.activity.id !== intent.activityId ||
          result.data.payment_method_id !== intent.methodId)) {
        feedback(uncertain);
        return;
      }
      const rejected = !result.ok && (action === 'new' && knownRejections.has(result.reason) ||
        result.reason === 'ENROLLMENT_ID_CONFLICT');
      if (result.ok || rejected) {
        const next = this.view.intents!.filter(saved => saved.id !== intent.id);
        await this.storage.write(access.owner, next);
        if (!current()) return;
        this.update({ intents: next });
      }
      if (result.ok) {
        this.cancelStatus();
        this.update({ detailId: result.data.id, rows: [result.data], loading: false, error: undefined });
        void this.refresh();
        return result.data;
      }
      if (refreshActivity.has(result.reason)) stale();
      if (result.reason === 'PAYMENT_METHOD_NOT_FOUND') stale(true);
      const message = messages[result.reason];
      feedback(rejected && message ? message :
        result.reason === 'ENROLLMENT_NOT_FOUND' ? 'The enrollment is not visible yet. The original request may still complete.' :
        message ? `${message} ${uncertain}` : uncertain);
    } catch {
      if (current()) {
        this.update({ intents: undefined });
        feedback(storageError);
      }
    } finally {
      if (current()) {
        this.joinRequest = undefined;
        this.update({ busy: false });
      }
    }
  }
}
