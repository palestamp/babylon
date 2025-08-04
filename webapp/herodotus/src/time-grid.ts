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

    // Create labels container
    this.labelsContainer = document.createElement('div');
    this.labelsContainer.className = 'timeline-grid-labels';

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

    // Render minor grid lines
    this.renderGridLines(gridConfig.minorUnit, gridConfig.minorInterval, 'minor', gridConfig.majorUnit);

    // Render major grid lines
    this.renderGridLines(gridConfig.majorUnit, gridConfig.majorInterval, 'major');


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
        line.style.cssText = `left: ${x}px;`;
        this.gridLinesContainer.appendChild(line);
      }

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
        label.style.cssText = `left: ${x + 6}px;`;

        label.textContent = formatGridLabel(currentDateTime, unit);
        this.labelsContainer.appendChild(label);
      }

      currentDateTime = addInterval(currentDateTime, interval, unit);
    }
  }
}