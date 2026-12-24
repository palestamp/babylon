/**
 * The application state and every action that can change it
 */

import type { Event, RenderingType, TimelineViewport, Canvas, SavedSearch } from '@app/types';

export interface Toast {
  id: number; // Makes two toasts with the same text distinct
  type: 'success' | 'error' | 'info';
  message: string;
}

export interface AppState {
  viewport: TimelineViewport;
  events: {
    items: Event[];
  };
  search: {
    results: Event[];
    loading: boolean;
  };
  canvas: {
    items: Canvas[];
    selectedId: number | null;
    loading: boolean;
    error: string | null;
  };
  savedSearch: {
    items: SavedSearch[]; // All saved searches, not only those of the selected canvas
    loading: boolean;
    error: string | null;
  };
  ui: {
    latestToast: Toast | null;
    panningActive: boolean;
    sidebarVisible: boolean;
  };
}

/**
 * All actions. Each `type` appears once with its exact payload, so the reducer
 * can narrow on `type` without casts and the compiler reports unhandled actions.
 */
export type Action =
  // Viewport
  | { type: 'VIEWPORT_SET'; payload: { viewport: TimelineViewport } }
  | { type: 'VIEWPORT_ZOOM'; payload: { factor: number; centerX: number; zoomLimits: { min: number; max: number } } }
  | { type: 'VIEWPORT_PAN'; payload: { deltaPixels: number } }
  | { type: 'VIEWPORT_RESIZE'; payload: { width: number; height: number } }
  // Events
  | { type: 'EVENTS_SET'; payload: { events: Event[] } }
  | { type: 'EVENTS_ADD'; payload: { event: Event } }
  | { type: 'EVENTS_UPDATE'; payload: { event: Event } }
  | { type: 'EVENTS_REMOVE'; payload: { eventId: number } }
  | { type: 'EVENTS_SET_RENDERING_TYPE'; payload: { eventId: number; renderingType: RenderingType } }
  // Search
  | { type: 'SEARCH_LOADING_START' }
  | { type: 'SEARCH_LOADING_END' }
  | { type: 'SEARCH_SET_RESULTS'; payload: { results: Event[] } }
  | { type: 'SEARCH_CLEAR' }
  // Canvases
  | { type: 'CANVAS_LOADING_START' }
  | { type: 'CANVAS_ERROR'; payload: { error: string } }
  | { type: 'CANVAS_SET'; payload: { canvases: Canvas[] } }
  | { type: 'CANVAS_ADD'; payload: { canvas: Canvas } }
  | { type: 'CANVAS_UPDATE'; payload: { canvas: Canvas } }
  | { type: 'CANVAS_REMOVE'; payload: { canvasId: number } }
  | { type: 'CANVAS_SELECT'; payload: { canvasId: number } }
  // Saved searches
  | { type: 'SAVED_SEARCH_LOADING_START' }
  | { type: 'SAVED_SEARCH_ERROR'; payload: { error: string } }
  | { type: 'SAVED_SEARCH_SET_ALL'; payload: { savedSearches: SavedSearch[] } }
  | { type: 'SAVED_SEARCH_ADD'; payload: { savedSearch: SavedSearch } }
  | { type: 'SAVED_SEARCH_UPDATE'; payload: { savedSearch: SavedSearch } }
  | { type: 'SAVED_SEARCH_REMOVE'; payload: { savedSearchId: number } }
  | { type: 'SAVED_SEARCH_CONNECT_TO_CANVAS'; payload: { savedSearchId: number; canvasId: number } }
  | { type: 'SAVED_SEARCH_DISCONNECT_FROM_CANVAS'; payload: { savedSearchId: number; canvasId: number } }
  // UI
  | { type: 'UI_TOAST_SHOW'; payload: { toast: Toast } }
  | { type: 'UI_SIDEBAR_SHOW' }
  | { type: 'UI_SIDEBAR_HIDE' }
  | { type: 'UI_PANNING_START' }
  | { type: 'UI_PANNING_END' };

export type StateSelector<T> = (state: AppState) => T;
export type StateSubscriber<T> = (value: T) => void;
