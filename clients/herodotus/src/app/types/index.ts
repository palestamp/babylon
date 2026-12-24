/**
 * Core type definitions for the timeline application
 */


export type TimeUnit = 'millennium' | 'century' | 'decade' | 'year' | 'month' | 'day' | 'hour' | 'minute';

export type EventType = 'continuous' | 'instant';

export type RenderingType = 'event' | 'marker';

export type EventId = number;

export interface Event {
  id: EventId;
  title: string;
  description: string;
  type: EventType;
  startTime: number; // Milliseconds since epoch
  endTime: number | null;   // Milliseconds since epoch, null for instant events
  renderingType: RenderingType;
}

export interface EventCreateRequest {
  title: string;
  description: string;
  event_type: EventType;
  start_timestamp_iso: string;
  end_timestamp_iso: string | null;
}

/** Values collected by the add and edit event forms */
export interface EventFormData {
  title: string;
  description: string;
  start_timestamp_iso: string;
  end_timestamp_iso: string; // Empty for instant events
  event_type: EventType;
}

export interface EventUpdateRequest extends EventCreateRequest {
  id: number;
}

export interface TimelineViewport {
  startDate: number;
  endDate: number;
  pixelsPerMillisecond: number;
  containerWidth: number;
  containerHeight: number;
}

/** The part of the viewport that decides which events are needed */
export type EventRange = Pick<TimelineViewport, 'startDate' | 'endDate' | 'pixelsPerMillisecond'>;

export interface EventPosition {
  x: number;
  trackIndex: number;
  width: number;
  event: Event;
}

export interface ApiResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface ApiError {
  detail?: string;
  [key: string]: any;
}

export interface TimeGridConfig {
  majorUnit: TimeUnit;
  minorUnit: TimeUnit;
  majorInterval: number;
  minorInterval: number;
}

export interface ZoomLevel {
  pixelsPerMillisecond: number;
  gridConfig: TimeGridConfig;
}

export type CanvasId = number;
export type SavedSearchId = number;

export interface Canvas {
  id: CanvasId;
  name: string;
  saved_searches?: SavedSearch[];
}

export interface SavedSearch {
  id: SavedSearchId;
  name: string;
  canvases: CanvasId[];
  query: string;
}

export interface CanvasCreateRequest {
  name: string;
}

export interface CanvasUpdateRequest extends CanvasCreateRequest {
  id: CanvasId;
}

export interface SavedSearchCreateRequest {
  name: string;
  canvases: CanvasId[];
  query: string;
}

export interface SavedSearchUpdateRequest extends SavedSearchCreateRequest {
  id: SavedSearchId;
}

// Event handlers
export type EventClickHandler = (event: Event) => void;
export type EventDoubleClickHandler = (event: Event) => void;
export type ViewportChangeHandler = (viewport: TimelineViewport) => void;
