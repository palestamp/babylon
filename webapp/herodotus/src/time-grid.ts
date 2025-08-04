/**
 * Time grid system with adaptive scaling for the timeline
 */

import type { TimelineViewport, TimeUnit, ZoomLevel } from './types.js';
import {
  MILLIS_PER_HOUR,
  MILLIS_PER_DAY,
  MILLIS_PER_WEEK,
  MILLIS_PER_MONTH,
  MILLIS_PER_YEAR,
  MILLIS_PER_DECADE,
  MILLIS_PER_CENTURY,
  MILLIS_PER_MILLENNIUM,
  now,
  toEpochMilli,
  fromEpochMilli,
  diffInMillis,
  alignTime,
  addInterval,
  formatGridLabel
} from './date-utils.js';


export class TimeGrid {
  private container: HTMLElement;
  private gridLinesContainer: HTMLElement;
  private labelsContainer: HTMLElement;
  private viewport: TimelineViewport;

  constructor(container: HTMLElement) {
    this.container = container;
    this.initializeGridContainers();
    this.viewport = this.getDefaultViewport();
  }

  private initializeGridContainers(): void {
    // Create grid lines container
    this.gridLinesContainer = document.createElement('div');
    this.gridLinesContainer.className = 'timeline-grid-lines';
    this.gridLinesContainer.style.cssText = `
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
      z-index: 1;
    `;

    // Create labels container
    this.labelsContainer = document.createElement('div');
    this.labelsContainer.className = 'timeline-grid-labels';
    this.labelsContainer.style.cssText = `
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 30px;
      pointer-events: none;
      z-index: 2;
      background: linear-gradient(to bottom, rgba(255, 255, 255, 0.9), rgba(255, 255, 255, 0.7));
      border-bottom: 1px solid #e0e0e0;
    `;

    this.container.appendChild(this.gridLinesContainer);
    this.container.appendChild(this.labelsContainer);
  }

  private getDefaultViewport(): TimelineViewport {
    const nowDateTime = now();
    const oneYearMillis = MILLIS_PER_YEAR;

    return {
      startDate: fromEpochMilli(toEpochMilli(nowDateTime) - oneYearMillis),
      endDate: fromEpochMilli(toEpochMilli(nowDateTime) + oneYearMillis),
      pixelsPerMillisecond: 0.001, // 1 pixel per second
      containerWidth: this.container.offsetWidth,
      containerHeight: this.container.offsetHeight
    };
  }

  updateViewport(viewport: TimelineViewport): void {
    this.viewport = viewport;
    this.renderGrid();
  }

  private getZoomLevel(): ZoomLevel {
    const { pixelsPerMillisecond, endDate, startDate } = this.viewport;

    // Define zoom thresholds (pixels per day)
    const viewPortMilliseconds = diffInMillis(startDate, endDate);

    if (viewPortMilliseconds < MILLIS_PER_HOUR) {
      // Very zoomed in - show hours
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'minute',
          minorUnit: 'minute',
          majorInterval: 5,
          minorInterval: 1,
        },
      }
    } else if (viewPortMilliseconds < MILLIS_PER_DAY) {
      // Medium zoom - show days
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'hour',
          minorUnit: 'hour',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_WEEK) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'day',
          minorUnit: 'day',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_MONTH) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'day',
          minorUnit: 'day',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_YEAR) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'month',
          minorUnit: 'day',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_DECADE) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'year',
          minorUnit: 'month',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_CENTURY) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'decade',
          minorUnit: 'year',
          majorInterval: 1,
          minorInterval: 5
        },
      };
    } else if (viewPortMilliseconds < MILLIS_PER_MILLENNIUM) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'century',
          minorUnit: 'decade',
          majorInterval: 1,
          minorInterval: 5
        },
      };
    } else {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'millenium',
          minorUnit: 'century',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    }
  }

  private renderGrid(): void {
    this.clearGrid();

    const zoomLevel = this.getZoomLevel();
    const { gridConfig } = zoomLevel;

    // Render major grid lines
    this.renderGridLines(gridConfig.majorUnit, gridConfig.majorInterval, 'major');

    // Render minor grid lines
    this.renderGridLines(gridConfig.minorUnit, gridConfig.minorInterval, 'minor', gridConfig.majorUnit);

    // Render labels
    this.renderLabels(gridConfig.majorUnit, gridConfig.majorInterval);
  }

  private clearGrid(): void {
    this.gridLinesContainer.innerHTML = '';
    this.labelsContainer.innerHTML = '';
  }

  private renderGridLines(unit: TimeUnit, interval: number, type: 'major' | 'minor', anchorUnit: TimeUnit | undefined = undefined): void {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = toEpochMilli(startDate);

    // In case anchorUnit specified we use it as an initial alignment, this connect minor grid with major.
    const gridAlignmentUnit = anchorUnit || unit;

    // Calculate the first grid line position
    let gridLineDateTime = alignTime(startDate, gridAlignmentUnit);

    while (toEpochMilli(gridLineDateTime) <= toEpochMilli(endDate)) {
      const currentTime = toEpochMilli(gridLineDateTime);
      const x = (currentTime - timelineStart) * pixelsPerMillisecond;

      if (x >= 0 && x <= this.viewport.containerWidth) {
        const line = document.createElement('div');
        line.className = `timeline-grid-line timeline-grid-line-${type}`;
        line.style.cssText = `
          position: absolute;
          left: ${x}px;
          top: 0;
          width: 1px;
          height: 100%;
          background-color: ${type === 'major' ? '#ccc' : '#eee'};
          opacity: ${type === 'major' ? '0.8' : '0.5'};
        `;
        this.gridLinesContainer.appendChild(line);
      }

      console.log(type, gridLineDateTime, interval, unit)
      gridLineDateTime = addInterval(gridLineDateTime, interval, unit);
    }
  }

  private renderLabels(unit: TimeUnit, interval: number): void {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = toEpochMilli(startDate);

    let currentDateTime = alignTime(startDate, unit);

    while (toEpochMilli(currentDateTime) <= toEpochMilli(endDate)) {
      const currentTime = toEpochMilli(currentDateTime);
      const x = (currentTime - timelineStart) * pixelsPerMillisecond;

      if (x >= 0 && x <= this.viewport.containerWidth) {
        const label = document.createElement('div');
        label.className = 'timeline-grid-label';
        label.style.cssText = `
          position: absolute;
          left: ${x + 4}px;
          top: 4px;
          font-size: 12px;
          font-weight: 500;
          color: #666;
          white-space: nowrap;
        `;

        label.textContent = formatGridLabel(currentDateTime, unit);
        this.labelsContainer.appendChild(label);
      }

      currentDateTime = addInterval(currentDateTime, interval, unit);
    }
  }
}