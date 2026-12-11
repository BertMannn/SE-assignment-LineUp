import { sportSlug, type Activity } from './activityApi.ts';
import type { DiscoveryResult } from './discoveryApi.ts';

export type DiscoveryError = Extract<DiscoveryResult<never>, { ok: false }>['reason'];
type Load<T> = { kind: 'loading' } | { kind: 'ready'; data: T } | { kind: 'error'; reason: DiscoveryError };
type Page = { kind: 'list'; result: Load<Activity[]> } | { kind: 'detail'; id: string; result: Load<Activity> };
export type DiscoveryView = { sport?: string; input: string; filterError?: string; page: Page };

type PlayerAccess = {
  accountId: string;
  list(sport: string | undefined, signal: AbortSignal): Promise<DiscoveryResult<Activity[]>>;
  detail(id: string, signal: AbortSignal): Promise<DiscoveryResult<Activity>>;
};

function emptyView(): DiscoveryView {
  return { input: '', page: { kind: 'list', result: { kind: 'loading' } } };
}

function loadResult<T>(result: DiscoveryResult<T>): Load<T> {
  return result.ok ? { kind: 'ready', data: result.data } : { kind: 'error', reason: result.reason };
}

export class DiscoveryController {
  private focused = false;
  private access?: PlayerAccess;
  private owner?: string;
  private request?: AbortController;
  private view = emptyView();
  private listeners = new Set<() => void>();

  getSnapshot = (): DiscoveryView | null => this.focused && this.access ? this.view : null;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private notify() {
    for (const listener of this.listeners) listener();
  }

  private clearResult() {
    this.request?.abort();
    this.request = undefined;
    this.view = { ...this.view, page: { ...this.view.page, result: { kind: 'loading' } } };
  }

  setAccess(access: PlayerAccess | undefined, retainSelection = false) {
    this.clearResult();
    if (access ? this.owner !== access.accountId : !retainSelection) {
      this.view = emptyView();
      this.owner = access?.accountId;
    }
    this.access = access;
    if (this.focused && access) void this.refresh();
    else this.notify();
  }

  setFocused(focused: boolean) {
    if (this.focused === focused) return;
    this.focused = focused;
    if (focused && this.access) void this.refresh();
    else {
      this.clearResult();
      this.notify();
    }
  }

  editSport(input: string) {
    if (!this.getSnapshot() || this.view.page.kind !== 'list') return;
    this.view = { ...this.view, input, filterError: undefined };
    this.notify();
  }

  applySport() {
    if (!this.getSnapshot() || this.view.page.kind !== 'list') return;
    if (!sportSlug.test(this.view.input)) {
      this.view = { ...this.view, filterError: 'Enter a lowercase sport slug, such as badminton or table-tennis.' };
      this.notify();
      return;
    }
    this.view = { ...this.view, sport: this.view.input, filterError: undefined };
    void this.refresh();
  }

  clearSport() {
    if (!this.getSnapshot() || this.view.page.kind !== 'list') return;
    this.view = { ...this.view, sport: undefined, input: '', filterError: undefined };
    void this.refresh();
  }

  open(id: string) {
    const page = this.view.page;
    if (!this.getSnapshot() || page.kind !== 'list' || page.result.kind !== 'ready' ||
        !page.result.data.some(activity => activity.id === id)) return;
    this.view = { ...this.view, page: { kind: 'detail', id, result: { kind: 'loading' } } };
    void this.refresh();
  }

  back() {
    if (!this.getSnapshot() || this.view.page.kind !== 'detail') return;
    this.view = { ...this.view, page: { kind: 'list', result: { kind: 'loading' } } };
    void this.refresh();
  }

  async refresh() {
    const access = this.access;
    if (!this.focused || !access) return;
    this.clearResult();
    const request = new AbortController();
    this.request = request;
    const { page, sport } = this.view;
    this.notify();
    const next: Page = page.kind === 'list'
      ? { kind: 'list', result: loadResult(await access.list(sport, request.signal)) }
      : { ...page, result: loadResult(await access.detail(page.id, request.signal)) };
    if (this.request !== request || request.signal.aborted) return;
    this.request = undefined;
    this.view = { ...this.view, page: next };
    this.notify();
  }
}
