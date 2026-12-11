import { compareMethods, type MethodResult, type PaymentMethod } from './paymentMethodsApi.ts';

type Access = {
  accountId: string;
  list(signal: AbortSignal): Promise<MethodResult<PaymentMethod[]>>;
  register(signal: AbortSignal): Promise<MethodResult<PaymentMethod>>;
};

export type MethodsView = {
  methods?: PaymentMethod[];
  selected?: string;
  phase: 'idle' | 'loading' | 'registering';
  recovery: 'none' | 'required' | 'checked';
  error?: string;
};

export class PaymentMethodsController {
  private access?: Access;
  private owner?: string;
  private focused = false;
  private request?: AbortController;
  private view: MethodsView = { phase: 'idle', recovery: 'none' };
  private listeners = new Set<() => void>();

  getSnapshot = (): MethodsView | null => this.focused && this.access ? this.view : null;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private update(patch: Partial<MethodsView>) {
    this.view = { ...this.view, ...patch };
    for (const listener of this.listeners) listener();
  }

  setAccess(access: Access | undefined, retain = false) {
    this.request?.abort();
    this.request = undefined;
    const sameOwner = access ? access.accountId === this.owner : retain;
    const recovery = this.view.phase === 'registering' ? 'required' : this.view.recovery;
    this.owner = access?.accountId ?? (retain ? this.owner : undefined);
    this.access = access;
    this.view = sameOwner
      ? { phase: 'idle', selected: this.view.selected, recovery }
      : { phase: 'idle', recovery: 'none' };
    if (access && this.focused) void this.refresh();
    else this.update({});
  }

  setFocused(focused: boolean) {
    if (this.focused === focused) return;
    this.focused = focused;
    if (focused && this.access && !this.request) void this.refresh();
    else this.update({});
  }

  clearProtectedData() {
    this.update({ methods: undefined, selected: undefined });
  }

  select(id: string) {
    if (!this.getSnapshot() || this.request || !this.view.methods?.some(method => method.id === id)) return;
    this.update({ selected: id });
  }

  async refresh() {
    const access = this.access;
    if (!access || !this.focused || this.request) return;
    const request = new AbortController();
    this.request = request;
    this.update({ phase: 'loading', methods: undefined, error: undefined });
    const result = await access.list(request.signal);
    if (this.request !== request) return;
    this.request = undefined;
    if (result.ok) {
      this.update({
        phase: 'idle', methods: result.data,
        selected: result.data.some(method => method.id === this.view.selected) ? this.view.selected : undefined,
        recovery: this.view.recovery === 'required' ? 'checked' : this.view.recovery,
      });
    } else {
      this.update({ phase: 'idle', error: 'Unable to refresh payment methods. Try refreshing again.' });
    }
  }

  async register() {
    const access = this.access;
    const methods = this.view.methods;
    if (!access || !this.focused || this.request || !methods || this.view.recovery === 'required') return;
    const request = new AbortController();
    this.request = request;
    this.update({ phase: 'registering', error: undefined, recovery: 'none' });
    const result = await access.register(request.signal);
    if (this.request !== request) return;
    this.request = undefined;
    if (result.ok && !methods.some(method => method.id === result.data.id)) {
      this.update({ phase: 'idle', methods: [...methods, result.data].sort(compareMethods) });
    } else if (!result.ok && result.reason === 'simulator-unavailable') {
      this.update({ phase: 'idle', error: 'The payment simulator is temporarily unavailable. Try again.' });
    } else {
      this.update({ phase: 'idle', recovery: 'required', methods: undefined });
      await this.refresh();
    }
  }
}
