/**
 * Core type definitions for the timeline application
 */

import { LocalDateTime } from '@js-joda/core';

export type TimeUnit = 'millenium' | 'century' | 'decade' | 'year' | 'month' | 'day' | 'hour' | 'minute';

export interface Event {
  id: number;
  title: string;
  description: string;
  start_timestamp: string; // ISO datetime string
  end_timestamp: string;   // ISO datetime string
  created_at: string;
  updated_at: string;
}

export interface EventCreateRequest {
  title: string;
  description: string;
  start_timestamp: string;
  end_timestamp: string;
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