/**
 * Core type definitions for the timeline application
 */

import { LocalDateTime } from '@js-joda/core';

export type TimeUnit = 'millenium' | 'century' | 'decade' | 'year' | 'month' | 'day' | 'hour' | 'minute';

export type EventType = 'continuous' | 'instant' | 'background';

export interface Event {
  id: number;
  title: string;
  description: string;
  eventType: EventType;
  startTime: number; // Milliseconds since epoch
  endTime: number | null;   // Milliseconds since epoch, null for instant events
  createdAt: number;      // Milliseconds since epoch
  updatedAt: number;      // Milliseconds since epoch
}

export interface EventCreateRequest {
  title: string;
  description: string;
  event_type: EventType;
  start_timestamp: string;
  end_timestamp: string | null;
}

export interface EventUpdateRequest extends EventCreateRequest {
  id: number;
}

export interface TimelineViewport {
  startDate: LocalDateTime;
  endDate: LocalDateTime;
  pixelsPerMillisecond: number;
  containerWidth: number;
  containerHeight: number;
}


export interface TimelinePosition {
  x: number;
  y: number;
}

export interface EventPosition extends TimelinePosition {
  width: number;
  height: number;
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

// Event handlers
export type EventClickHandler = (event: Event) => void;
export type EventDoubleClickHandler = (event: Event) => void;
export type ViewportChangeHandler = (viewport: TimelineViewport) => void;