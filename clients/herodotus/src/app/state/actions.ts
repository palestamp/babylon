/**
 * Action creators
 */

import type { Action, Toast } from './types.js';
import type { Event, RenderingType, TimelineViewport, Canvas, SavedSearch } from '@app/types';

let nextToastId = 1;

const showToast = (type: Toast['type'], message: string): Action =>
  ({ type: 'UI_TOAST_SHOW', payload: { toast: { id: nextToastId++, type, message } } });

export const Actions = {
  viewport: {
    set: (viewport: TimelineViewport): Action => ({ type: 'VIEWPORT_SET', payload: { viewport } }),
    zoom: (factor: number, centerX: number, zoomLimits: { min: number; max: number }): Action =>
      ({ type: 'VIEWPORT_ZOOM', payload: { factor, centerX, zoomLimits } }),
    pan: (deltaPixels: number): Action => ({ type: 'VIEWPORT_PAN', payload: { deltaPixels } }),
    resize: (width: number, height: number): Action => ({ type: 'VIEWPORT_RESIZE', payload: { width, height } }),
  },

  events: {
    set: (events: Event[]): Action => ({ type: 'EVENTS_SET', payload: { events } }),
    add: (event: Event): Action => ({ type: 'EVENTS_ADD', payload: { event } }),
    update: (event: Event): Action => ({ type: 'EVENTS_UPDATE', payload: { event } }),
    remove: (eventId: number): Action => ({ type: 'EVENTS_REMOVE', payload: { eventId } }),
    setRenderingType: (eventId: number, renderingType: RenderingType): Action =>
      ({ type: 'EVENTS_SET_RENDERING_TYPE', payload: { eventId, renderingType } }),
  },

  search: {
    loadingStart: (): Action => ({ type: 'SEARCH_LOADING_START' }),
    loadingEnd: (): Action => ({ type: 'SEARCH_LOADING_END' }),
    setResults: (results: Event[]): Action => ({ type: 'SEARCH_SET_RESULTS', payload: { results } }),
    clear: (): Action => ({ type: 'SEARCH_CLEAR' }),
  },

  canvas: {
    loadingStart: (): Action => ({ type: 'CANVAS_LOADING_START' }),
    error: (error: string): Action => ({ type: 'CANVAS_ERROR', payload: { error } }),
    set: (canvases: Canvas[]): Action => ({ type: 'CANVAS_SET', payload: { canvases } }),
    add: (canvas: Canvas): Action => ({ type: 'CANVAS_ADD', payload: { canvas } }),
    update: (canvas: Canvas): Action => ({ type: 'CANVAS_UPDATE', payload: { canvas } }),
    remove: (canvasId: number): Action => ({ type: 'CANVAS_REMOVE', payload: { canvasId } }),
    select: (canvasId: number): Action => ({ type: 'CANVAS_SELECT', payload: { canvasId } }),
  },

  savedSearch: {
    loadingStart: (): Action => ({ type: 'SAVED_SEARCH_LOADING_START' }),
    error: (error: string): Action => ({ type: 'SAVED_SEARCH_ERROR', payload: { error } }),
    setAll: (savedSearches: SavedSearch[]): Action => ({ type: 'SAVED_SEARCH_SET_ALL', payload: { savedSearches } }),
    add: (savedSearch: SavedSearch): Action => ({ type: 'SAVED_SEARCH_ADD', payload: { savedSearch } }),
    update: (savedSearch: SavedSearch): Action => ({ type: 'SAVED_SEARCH_UPDATE', payload: { savedSearch } }),
    remove: (savedSearchId: number): Action => ({ type: 'SAVED_SEARCH_REMOVE', payload: { savedSearchId } }),
    connectToCanvas: (savedSearchId: number, canvasId: number): Action =>
      ({ type: 'SAVED_SEARCH_CONNECT_TO_CANVAS', payload: { savedSearchId, canvasId } }),
    disconnectFromCanvas: (savedSearchId: number, canvasId: number): Action =>
      ({ type: 'SAVED_SEARCH_DISCONNECT_FROM_CANVAS', payload: { savedSearchId, canvasId } }),
  },

  ui: {
    sidebarShow: (): Action => ({ type: 'UI_SIDEBAR_SHOW' }),
    sidebarHide: (): Action => ({ type: 'UI_SIDEBAR_HIDE' }),
    panningStart: (): Action => ({ type: 'UI_PANNING_START' }),
    panningEnd: (): Action => ({ type: 'UI_PANNING_END' }),
  },

  showSuccessToast: (message: string): Action => showToast('success', message),
  showErrorToast: (message: string): Action => showToast('error', message),
  showInfoToast: (message: string): Action => showToast('info', message),
};
