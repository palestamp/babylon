/**
 * Viewport Service - Pure calculation functions for viewport management
 * Extracted from TimelineContainer to separate viewport logic from UI concerns
 */

import type { EventRange, TimelineViewport } from '@app/types';
import { Duration } from '@js-joda/core';
import {
  now,
  toEpochMillis,
  fromEpochMillis,
  MILLIS_PER_YEAR
} from '@app/utils/date-utils.js';

/**
 * Viewport calculation service interface
 * Handles all viewport-related calculations and state transitions
 */
export interface IViewportService {
  /**
   * Create initial viewport based on container dimensions
   */
  createInitialViewport(containerWidth: number, containerHeight: number): TimelineViewport;

  /**
   * Calculate new viewport after zoom operation
   */
  calculateZoom(
    currentViewport: TimelineViewport,
    zoomFactor: number,
    centerX: number,
    zoomLimits: { min: number; max: number }
  ): TimelineViewport;

  /**
   * Calculate new viewport after pan operation
   */
  calculatePan(
    currentViewport: TimelineViewport,
    deltaPixels: number
  ): TimelineViewport;

  /**
   * Calculate new viewport after container resize
   */
  calculateResize(
    currentViewport: TimelineViewport,
    newWidth: number,
    newHeight: number
  ): TimelineViewport;

  /**
   * Calculate viewport bounds for event loading with buffer
   */
  calculateEventLoadingBounds(
    viewport: EventRange,
    bufferRatio: number
  ): {
    startTime: number;
    endTime: number;
    minEventDurationMillis: number;
  };

  /**
   * Apply zoom limits to prevent extreme zoom levels
   */
  applyZoomLimits(
    pixelsPerMs: number,
    limits: { min: number; max: number }
  ): number;

  /**
   * Calculate viewport for "go to today" navigation
   */
  calculateGoToToday(currentViewport: TimelineViewport): TimelineViewport;

  /**
   * Calculate viewport for keyboard pan operations
   */
  calculateKeyboardPan(
    viewport: TimelineViewport,
    direction: 'left' | 'right'
  ): number;

  /**
   * Calculate viewport for keyboard zoom operations
   */
  calculateKeyboardZoom(
    viewport: TimelineViewport,
    direction: 'in' | 'out',
    zoomLimits: { min: number; max: number }
  ): TimelineViewport;

  /**
   * Calculate visible time bounds with buffer for viewport culling
   * Used to filter events before expensive position calculations
   */
  calculateVisibleTimeBounds(
    viewport: TimelineViewport,
    bufferRatio?: number
  ): { startTime: number; endTime: number };
}

export class ViewportService implements IViewportService {

  createInitialViewport(containerWidth: number, containerHeight: number): TimelineViewport {
    const nowDateTime = now();
    const oneYearMillis = MILLIS_PER_YEAR;
    const timeRange = 500 * oneYearMillis; // 500 years default range

    return {
      startDate: toEpochMillis(nowDateTime.minusYears(500)),
      endDate: toEpochMillis(nowDateTime),
      pixelsPerMillisecond: containerWidth / timeRange,
      containerWidth,
      containerHeight
    };
  }

  calculateZoom(
    currentViewport: TimelineViewport,
    zoomFactor: number,
    centerX: number,
    zoomLimits: { min: number; max: number }
  ): TimelineViewport {
    const { startDate, endDate, pixelsPerMillisecond, containerWidth } = currentViewport;

    // Calculate the time at the center point
    const centerTime = startDate + (centerX / pixelsPerMillisecond);

    // Calculate new time range
    const newTimeRange = (endDate - startDate) / zoomFactor;

    // Calculate new pixelsPerMillisecond based on the new time range
    const newPixelsPerMs = containerWidth / newTimeRange;

    // Apply zoom limits
    const clampedPixelsPerMs = this.applyZoomLimits(newPixelsPerMs, zoomLimits);

    if (clampedPixelsPerMs === pixelsPerMillisecond) {
      return currentViewport; // No change
    }

    // Recalculate time range if clamped
    const finalTimeRange = containerWidth / clampedPixelsPerMs;
    const centerRatio = centerX / containerWidth;

    const newStartTime = centerTime - (finalTimeRange * centerRatio);
    const newEndTime = newStartTime + finalTimeRange;

    return {
      ...currentViewport,
      startDate: newStartTime,
      endDate: newEndTime,
      pixelsPerMillisecond: clampedPixelsPerMs
    };
  }

  calculatePan(
    currentViewport: TimelineViewport,
    deltaPixels: number
  ): TimelineViewport {
    const { startDate, endDate, pixelsPerMillisecond } = currentViewport;
    const deltaTime = deltaPixels / pixelsPerMillisecond;

    const newStartTime = startDate + deltaTime;
    const newEndTime = endDate + deltaTime;

    return {
      ...currentViewport,
      startDate: newStartTime,
      endDate: newEndTime,
    };
  }

  calculateResize(
    currentViewport: TimelineViewport,
    newWidth: number,
    newHeight: number
  ): TimelineViewport {
    return {
      ...currentViewport,
      containerWidth: newWidth,
      containerHeight: newHeight
    };
  }

  calculateEventLoadingBounds(
    viewport: EventRange,
    bufferRatio: number = 0.5
  ): {
    startTime: number;
    endTime: number;
    minEventDurationMillis: number;
  } {
    const { startDate, endDate, pixelsPerMillisecond } = viewport;

    // Add buffer to viewport bounds
    const surplusMillis = (endDate - startDate) * bufferRatio;
    const surplus = Duration.ofMillis(surplusMillis);
    const bufferedStartDate = fromEpochMillis(startDate).minus(surplus);
    const bufferedEndDate = fromEpochMillis(endDate).plus(surplus);

    // Calculate minimum event duration (3 pixels minimum)
    const minEventDurationMillis = 3 * 1.0 / pixelsPerMillisecond;

    return {
      startTime: toEpochMillis(bufferedStartDate),
      endTime: toEpochMillis(bufferedEndDate),
      minEventDurationMillis
    };
  }

  applyZoomLimits(
    pixelsPerMs: number,
    limits: { min: number; max: number }
  ): number {
    return Math.max(limits.min, Math.min(limits.max, pixelsPerMs));
  }

  /**
   * Calculate viewport bounds for specific navigation actions
   */
  calculateGoToToday(currentViewport: TimelineViewport): TimelineViewport {
    const nowDateTime = now();
    const oneDayMillis = Duration.ofDays(1).toMillis();
    const timeRange = 2 * oneDayMillis; // 2 days total
    const pixelsPerMs = currentViewport.containerWidth / timeRange;

    // Apply zoom limits (assuming reasonable defaults)
    const zoomLimits = { min: 0.00000000001, max: 10 };
    const clampedPixelsPerMs = this.applyZoomLimits(pixelsPerMs, zoomLimits);

    return {
      ...currentViewport,
      startDate: toEpochMillis(nowDateTime) - oneDayMillis,
      endDate: toEpochMillis(nowDateTime) + oneDayMillis,
      pixelsPerMillisecond: clampedPixelsPerMs
    };
  }

  /**
   * Calculate pan amount for keyboard navigation
   */
  calculateKeyboardPan(viewport: TimelineViewport, direction: 'left' | 'right'): number {
    const { containerWidth } = viewport;
    const panAmount = containerWidth * 0.1; // 10% of viewport
    const deltaPixels = direction === 'left' ? -panAmount : panAmount;

    return  deltaPixels;
  }

  /**
   * Calculate zoom for keyboard navigation
   */
  calculateKeyboardZoom(
    viewport: TimelineViewport,
    direction: 'in' | 'out',
    zoomLimits: { min: number; max: number }
  ): TimelineViewport {
    const { containerWidth } = viewport;
    const zoomFactor = direction === 'in' ? 1.2 : 0.8;
    const centerX = containerWidth / 2;

    return this.calculateZoom(viewport, zoomFactor, centerX, zoomLimits);
  }

  /**
   * Calculate visible time bounds with buffer for viewport culling
   * Used to filter events before expensive position calculations
   */
  calculateVisibleTimeBounds(
    viewport: TimelineViewport,
    bufferRatio: number = 0.2
  ): { startTime: number; endTime: number } {
    const { startDate, endDate, containerWidth, pixelsPerMillisecond } = viewport;
    const bufferTime = (containerWidth * bufferRatio) / pixelsPerMillisecond;

    return {
      startTime: startDate - bufferTime,
      endTime: endDate + bufferTime
    };
  }
}
