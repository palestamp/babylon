/**
 * Time grid system with adaptive scaling for the timeline
 */

import type { TimelineViewport, TimeGridConfig, ZoomLevel } from './types.js';

const MILLIS_PER_HOUR = 60 * 60 * 1000;
const MILLIS_PER_DAY = 24 * MILLIS_PER_HOUR;
const MILLIS_PER_WEEK = 7 * MILLIS_PER_DAY;
const MILLIS_PER_MONTH = 30 * MILLIS_PER_DAY;
const MILLIS_PER_YEAR = 365 * MILLIS_PER_DAY;
const MILLIS_PER_DECADE = 10 * MILLIS_PER_YEAR;
const MILLIS_PER_CENTURY = 100 * MILLIS_PER_YEAR;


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
    const now = new Date();
    const oneYear = 365 * 24 * 60 * 60 * 1000;

    return {
      startDate: new Date(now.getTime() - oneYear),
      endDate: new Date(now.getTime() + oneYear),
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
    const viewPortMilliseconds = endDate.getTime() - startDate.getTime();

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
          minorInterval: 1
        },
      };
    } else {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'century',
          minorUnit: 'decade',
          majorInterval: 1,
          minorInterval: 1
        },
      };

    }
  }

  private renderGrid(): void {
    this.clearGrid();

    console.log("rendering grid")
    const zoomLevel = this.getZoomLevel();
    const { gridConfig } = zoomLevel;

    // Render major grid lines
    this.renderGridLines(gridConfig.majorUnit, gridConfig.majorInterval, 'major');

    // Render minor grid lines
    this.renderGridLines(gridConfig.minorUnit, gridConfig.minorInterval, 'minor');

    // Render labels
    this.renderLabels(gridConfig.majorUnit, gridConfig.majorInterval);
    console.log("rendered")
  }

  private clearGrid(): void {
    this.gridLinesContainer.innerHTML = '';
    this.labelsContainer.innerHTML = '';
  }

  private renderGridLines(unit: string, interval: number, type: 'major' | 'minor'): void {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = startDate.getTime();

    // Calculate the first grid line position
    let currentTime = this.getAlignedTime(startDate, unit, interval);

    while (currentTime <= endDate.getTime()) {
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

      currentTime = this.getNextTime(currentTime, unit, interval);
    }
  }

  private renderLabels(unit: string, interval: number): void {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = startDate.getTime();

    let currentTime = this.getAlignedTime(startDate, unit, interval);

    while (currentTime <= endDate.getTime()) {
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

        label.textContent = this.formatLabel(new Date(currentTime), unit);
        this.labelsContainer.appendChild(label);
      }

      currentTime = this.getNextTime(currentTime, unit, interval);
    }
  }

  private getAlignedTime(date: Date, unit: string, interval: number): number {
    const d = new Date(date);

    switch (unit) {
      case 'century':
        const century = Math.floor(d.getFullYear() / 100) * 100;
        d.setFullYear(Math.floor(century / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case 'decade':
        const decade = Math.floor(d.getFullYear() / 10) * 10;
        d.setFullYear(Math.floor(decade / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case 'year':
        d.setFullYear(Math.floor(d.getFullYear() / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case 'month':
        d.setDate(1);
        d.setHours(0, 0, 0, 0);
        break;
      case 'day':
        d.setHours(0, 0, 0, 0);
        break;
      case 'hour':
        d.setMinutes(0, 0, 0);
        break;
      case 'minute':
        d.setSeconds(0, 0);
        break;
    }

    return d.getTime();
  }

  private getNextTime(currentTime: number, unit: string, interval: number): number {
    const date = new Date(currentTime);

    switch (unit) {
      case 'century':
        date.setFullYear(date.getFullYear() + (interval * 100));
        break;
      case 'decade':
        date.setFullYear(date.getFullYear() + (interval * 10));
        break;
      case 'year':
        date.setFullYear(date.getFullYear() + interval);
        break;
      case 'month':
        date.setMonth(date.getMonth() + interval);
        break;
      case 'day':
        date.setDate(date.getDate() + interval);
        break;
      case 'hour':
        date.setHours(date.getHours() + interval);
        break;
      case 'minute':
        date.setMinutes(date.getMinutes() + interval);
        break;
    }

    return date.getTime();
  }

  private formatLabel(date: Date, unit: string): string {
    const locale = 'en-GB';
    switch (unit) {
      case 'century':
        const century = Math.floor(date.getFullYear() / 100) + 1;
        return `${century}${this.getOrdinalSuffix(century)} century`;
      case 'decade':
        return `${date.getFullYear()}s`;
      case 'year':
        return date.getFullYear().toString();
      case 'month':
        return date.toLocaleDateString(locale, { year: 'numeric', month: 'short' });
      case 'day':
        return date.toLocaleDateString(locale, { month: 'short', day: 'numeric' });
      case 'hour':
        return date.toLocaleTimeString(locale, {
          hour: '2-digit'
        });
      default:
        return date.toLocaleTimeString(locale, {
          minute: '2-digit'
        });
    }
  }

  private getOrdinalSuffix(num: number): string {
    const j = num % 10;
    const k = num % 100;
    if (j == 1 && k != 11) {
      return 'st';
    }
    if (j == 2 && k != 12) {
      return 'nd';
    }
    if (j == 3 && k != 13) {
      return 'rd';
    }
    return 'th';
  }

  getShowEventDetails(): boolean {
    return this.getZoomLevel().showEventDetails;
  }
}