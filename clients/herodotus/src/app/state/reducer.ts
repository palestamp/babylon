/**
 * Initial state and the pure function that applies an action to it
 */

import type { AppState, Action } from './types.js';
import type { SavedSearch } from '@app/types';
import { ViewportService } from '@app/utils/viewport-service.js';

const viewportService = new ViewportService();

export function createInitialState(): AppState {
  return {
    viewport: {
      startDate: 0,
      endDate: 0,
      pixelsPerMillisecond: 0.001,
      containerWidth: 800,
      containerHeight: 600
    },
    events: { items: [] },
    search: { results: [], loading: false },
    canvas: { items: [], selectedId: null, loading: false, error: null },
    savedSearch: { items: [], loading: false, error: null },
    ui: { latestToast: null, panningActive: false, sidebarVisible: false }
  };
}

/** Never modifies `state` or the action's payload */
export function reduce(state: AppState, action: Action): AppState {
  const events = (change: Partial<AppState['events']>) => ({ ...state, events: { ...state.events, ...change } });
  const search = (change: Partial<AppState['search']>) => ({ ...state, search: { ...state.search, ...change } });
  const canvas = (change: Partial<AppState['canvas']>) => ({ ...state, canvas: { ...state.canvas, ...change } });
  const savedSearch = (change: Partial<AppState['savedSearch']>) =>
    ({ ...state, savedSearch: { ...state.savedSearch, ...change } });
  const ui = (change: Partial<AppState['ui']>) => ({ ...state, ui: { ...state.ui, ...change } });
  const changeSavedSearch = (id: number, change: (item: SavedSearch) => SavedSearch) =>
    savedSearch({ items: state.savedSearch.items.map(item => item.id === id ? change(item) : item) });

  switch (action.type) {
    case 'VIEWPORT_SET':
      return { ...state, viewport: action.payload.viewport };
    case 'VIEWPORT_ZOOM': {
      const { factor, centerX, zoomLimits } = action.payload;
      return { ...state, viewport: viewportService.calculateZoom(state.viewport, factor, centerX, zoomLimits) };
    }
    case 'VIEWPORT_PAN':
      return { ...state, viewport: viewportService.calculatePan(state.viewport, action.payload.deltaPixels) };
    case 'VIEWPORT_RESIZE': {
      const { width, height } = action.payload;
      return { ...state, viewport: viewportService.calculateResize(state.viewport, width, height) };
    }

    case 'EVENTS_SET':
      return events({ items: action.payload.events });
    case 'EVENTS_ADD':
      return events({ items: [...state.events.items, action.payload.event] });
    case 'EVENTS_UPDATE': {
      // The rendering type belongs to the canvas/event pair, so an updated event arrives without
      // the right value; keep the one we have.
      const updated = action.payload.event;
      return events({
        items: state.events.items.map(item =>
          item.id === updated.id ? { ...updated, renderingType: item.renderingType } : item)
      });
    }
    case 'EVENTS_REMOVE':
      return events({ items: state.events.items.filter(item => item.id !== action.payload.eventId) });
    case 'EVENTS_SET_RENDERING_TYPE': {
      const { eventId, renderingType } = action.payload;
      return events({ items: state.events.items.map(item => item.id === eventId ? { ...item, renderingType } : item) });
    }

    case 'SEARCH_LOADING_START':
      return search({ loading: true });
    case 'SEARCH_LOADING_END':
      return search({ loading: false });
    case 'SEARCH_SET_RESULTS':
      return search({ results: action.payload.results, loading: false });
    case 'SEARCH_CLEAR':
      return search({ results: [], loading: false });

    case 'CANVAS_LOADING_START':
      return canvas({ loading: true, error: null });
    case 'CANVAS_ERROR':
      return canvas({ loading: false, error: action.payload.error });
    case 'CANVAS_SET':
      return canvas({ items: action.payload.canvases, loading: false, error: null });
    case 'CANVAS_ADD':
      return canvas({ items: [...state.canvas.items, action.payload.canvas] });
    case 'CANVAS_UPDATE': {
      const updated = action.payload.canvas;
      return canvas({ items: state.canvas.items.map(item => item.id === updated.id ? updated : item) });
    }
    case 'CANVAS_REMOVE': {
      const { canvasId } = action.payload;
      return canvas({
        items: state.canvas.items.filter(item => item.id !== canvasId),
        selectedId: state.canvas.selectedId === canvasId ? null : state.canvas.selectedId
      });
    }
    case 'CANVAS_SELECT':
      return canvas({ selectedId: action.payload.canvasId });

    case 'SAVED_SEARCH_LOADING_START':
      return savedSearch({ loading: true, error: null });
    case 'SAVED_SEARCH_ERROR':
      return savedSearch({ loading: false, error: action.payload.error });
    case 'SAVED_SEARCH_SET_ALL':
      return savedSearch({ items: action.payload.savedSearches, loading: false, error: null });
    case 'SAVED_SEARCH_ADD':
      return savedSearch({ items: [...state.savedSearch.items, action.payload.savedSearch] });
    case 'SAVED_SEARCH_UPDATE':
      return changeSavedSearch(action.payload.savedSearch.id, () => action.payload.savedSearch);
    case 'SAVED_SEARCH_REMOVE':
      return savedSearch({ items: state.savedSearch.items.filter(item => item.id !== action.payload.savedSearchId) });
    case 'SAVED_SEARCH_CONNECT_TO_CANVAS': {
      const { savedSearchId, canvasId } = action.payload;
      return changeSavedSearch(savedSearchId, item => ({ ...item, canvases: [...item.canvases, canvasId] }));
    }
    case 'SAVED_SEARCH_DISCONNECT_FROM_CANVAS': {
      const { savedSearchId, canvasId } = action.payload;
      return changeSavedSearch(savedSearchId, item =>
        ({ ...item, canvases: item.canvases.filter(id => id !== canvasId) }));
    }

    case 'UI_TOAST_SHOW':
      return ui({ latestToast: action.payload.toast });
    case 'UI_SIDEBAR_SHOW':
      return ui({ sidebarVisible: true });
    case 'UI_SIDEBAR_HIDE':
      return ui({ sidebarVisible: false });
    case 'UI_PANNING_START':
      return ui({ panningActive: true });
    case 'UI_PANNING_END':
      return ui({ panningActive: false });

    default: {
      // Fails to compile when an action above is not handled
      const unhandled: never = action;
      throw new Error(`Unhandled action: ${JSON.stringify(unhandled)}`);
    }
  }
}
