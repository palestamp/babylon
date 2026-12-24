/**
 * StateManager - holds the application state and tells subscribers when their part changes
 */

import type { AppState, Action, StateSelector, StateSubscriber } from './types.js';
import { createInitialState, reduce } from './reducer.js';

interface Subscription<T> {
  selector: StateSelector<T>;
  callback: StateSubscriber<T>;
  lastValue: T;
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;

  const entries = Object.entries(a);
  const other = new Map(Object.entries(b));
  return entries.length === other.size
    && entries.every(([key, value]) => other.has(key) && deepEqual(value, other.get(key)));
}

export class StateManager {
  private state: AppState = createInitialState();
  private subscriptions = new Set<Subscription<any>>();
  private debug = false;

  /** The current state. Change it only by dispatching actions. */
  getState(): AppState {
    return this.state;
  }

  dispatch(action: Action): void {
    const previous = this.state;
    this.state = reduce(previous, action);

    if (this.debug) {
      console.log(action.type, { action, previous, next: this.state });
    }

    for (const subscription of this.subscriptions) {
      this.notify(subscription);
    }
  }

  /**
   * Call back with the selected value now, and again whenever it changes.
   * Returns a function that ends the subscription.
   */
  subscribe<T>(selector: StateSelector<T>, callback: StateSubscriber<T>): () => void {
    const subscription: Subscription<T> = { selector, callback, lastValue: selector(this.state) };
    this.subscriptions.add(subscription);
    callback(subscription.lastValue);

    return () => {
      this.subscriptions.delete(subscription);
    };
  }

  /** Log every action. In the browser console: stateManager.setDebugMode(true) */
  setDebugMode(enabled: boolean): void {
    this.debug = enabled;
  }

  private notify<T>(subscription: Subscription<T>): void {
    try {
      const value = subscription.selector(this.state);
      if (deepEqual(value, subscription.lastValue)) return;

      subscription.lastValue = value;
      subscription.callback(value);
    } catch (error) {
      // Keep the subscription: one failed update must not freeze that part of the UI
      console.error('Error in state subscription:', error);
    }
  }
}
