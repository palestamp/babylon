/**
 * Centralized state for the timeline application
 */

import type { Action, StateSelector, StateSubscriber } from './types.js';
import { StateManager } from './state-manager.js';

export type { AppState, Action, Toast } from './types.js';
export { Actions } from './actions.js';
export { StateManager } from './state-manager.js';

let stateManager = new StateManager();

export function getStateManager(): StateManager {
  return stateManager;
}

/** Start again from the initial state, without subscribers */
export function initializeStateManager(): StateManager {
  stateManager = new StateManager();
  return stateManager;
}

/** Subscribe to part of the state. Returns a function that ends the subscription. */
export function useStateSelector<T>(selector: StateSelector<T>, callback: StateSubscriber<T>): () => void {
  return stateManager.subscribe(selector, callback);
}

export function dispatch(action: Action): void {
  stateManager.dispatch(action);
}
