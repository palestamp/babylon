/**
 * Service layer interfaces for clean separation of concerns
 * Defines contracts between UI components and business logic
 *
 * Services call the API and write the result to the store. They never open dialogs or
 * show notifications: components do that. Every failure is thrown as a ServiceError.
 */

import type { Event, EventFormData, EventRange, Canvas, SavedSearch, CanvasCreateRequest, CanvasUpdateRequest, SavedSearchCreateRequest, SavedSearchUpdateRequest, RenderingType } from '@app/types';

/**
 * Event management service interface
 * Handles all event CRUD operations, data transformation, and error handling
 */
export interface IEventService {
  /**
   * Create a new event from form data
   */
  createEvent(formData: EventFormData): Promise<Event>;

  /**
   * Update an existing event with new form data
   */
  updateEvent(eventId: number, formData: EventFormData): Promise<Event>;

  /**
   * Delete an event by ID
   */
  deleteEvent(eventId: number): Promise<void>;

  /**
   * Load a specific event by ID (for edit operations)
   */
  loadEvent(eventId: number): Promise<Event>;

  /**
   * Replace the loaded events with those needed for a time range, plus a buffer on each side.
   * Does nothing with the reply once `signal` is aborted.
   */
  loadEventsInRange(range: EventRange, canvasId: number | null, signal: AbortSignal): Promise<void>;

  /**
   * Change how an event is shown on a canvas
   */
  setEventRenderingType(eventId: number, canvasId: number, renderingType: RenderingType): Promise<void>;
}

/**
 * Search service interface
 * Handles search operations and result management
 */
export interface ISearchService {
  /**
   * Search for events by query string
   */
  searchEvents(query: string): Promise<void>;

  /**
   * Clear search results and query
   */
  clearSearch(): void;
}

/**
 * Canvas management service interface
 * Handles all canvas CRUD operations and error handling
 */
export interface ICanvasService {
  /**
   * Create a new canvas
   */
  createCanvas(canvasData: CanvasCreateRequest): Promise<Canvas>;

  /**
   * Update an existing canvas
   */
  updateCanvas(canvasId: number, canvasData: CanvasUpdateRequest): Promise<Canvas>;

  /**
   * Delete a canvas by ID
   */
  deleteCanvas(canvasId: number): Promise<void>;

  /**
   * Load all canvases
   */
  loadCanvases(): Promise<void>;
}

/**
 * SavedSearch management service interface
 * Handles all saved search CRUD operations and error handling
 */
export interface ISavedSearchService {
  /**
   * Create a new saved search
   */
  createSavedSearch(savedSearchData: SavedSearchCreateRequest): Promise<SavedSearch>;

  /**
   * Update an existing saved search
   */
  updateSavedSearch(savedSearchId: number, savedSearchData: SavedSearchUpdateRequest): Promise<SavedSearch>;

  /**
   * Delete a saved search by ID
   */
  deleteSavedSearch(savedSearchId: number): Promise<void>;

  /**
   * Load all saved searches in the system (not filtered by canvas)
   */
  loadAllSavedSearches(): Promise<void>;

  /**
   * Connect a saved search to a canvas
   */
  connectSavedSearchToCanvas(savedSearchId: number, canvasId: number): Promise<void>;

  /**
   * Disconnect a saved search from a canvas
   */
  disconnectSavedSearchFromCanvas(savedSearchId: number, canvasId: number): Promise<void>;
}

/**
 * Service factory interface for dependency injection
 */
export interface IServiceFactory {
  createEventService(): IEventService;
  createSearchService(): ISearchService;
  createCanvasService(): ICanvasService;
  createSavedSearchService(): ISavedSearchService;
}
