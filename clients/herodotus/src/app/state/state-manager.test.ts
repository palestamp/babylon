import { describe, expect, it, vi } from 'vitest';
import { Actions, StateManager } from './index.js';

describe('StateManager', () => {
  it('keeps notifying a subscriber after it throws', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const store = new StateManager();
    const seen: boolean[] = [];
    store.subscribe(state => state.ui.sidebarVisible, visible => {
      seen.push(visible);
      if (seen.length === 2) throw new Error('one-off');
    });

    store.dispatch(Actions.ui.sidebarShow());
    store.dispatch(Actions.ui.sidebarHide());
    store.dispatch(Actions.ui.sidebarShow());

    expect(seen).toEqual([false, true, false, true]);
  });

  it('reports only real changes, and shows a repeated toast again', () => {
    const store = new StateManager();
    const toasts: unknown[] = [];
    const results = vi.fn();
    const unsubscribe = store.subscribe(state => state.ui.latestToast?.message, () => {});
    store.subscribe(state => state.ui.latestToast, toast => toasts.push(toast?.message));
    store.subscribe(state => state.search.results, results);
    unsubscribe();

    store.dispatch(Actions.showErrorToast('Offline'));
    store.dispatch(Actions.showErrorToast('Offline'));
    store.dispatch(Actions.search.setResults([])); // Equal to the current value

    expect(toasts).toEqual([undefined, 'Offline', 'Offline']);
    expect(results).toHaveBeenCalledTimes(1);
  });
});
