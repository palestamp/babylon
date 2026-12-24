/**
 * Time grid system with adaptive scaling for the timeline
 */

import type {
  TimeGridConfig,
  TimelineViewport,
  TimeUnit,
  ZoomLevel,
} from '@app/types';
import {
  MILLIS_PER_HOUR,
  MILLIS_PER_DAY,
  MILLIS_PER_WEEK,
  MILLIS_PER_MONTH,
  MILLIS_PER_YEAR,
  MILLIS_PER_DECADE,
  MILLIS_PER_CENTURY,
  MILLIS_PER_MILLENNIUM,
  toEpochMillis,
  fromEpochMillis,
  alignTime,
  addInterval,
  formatGridLabel
} from '@app/utils/date-utils';


type GridLineType = 'major' | 'minor';

interface GridComponent {
  ts: number,
  x: number,
  unit: TimeUnit,
  interval: number,
  type: GridLineType,
  label?: string,
}

export class TimeGrid {
  private container: HTMLElement;
  private gridLinesContainer: HTMLElement;
  private labelsContainer: HTMLElement;

  constructor() {
    this.container = document.createElement('div');

    // Create grid lines container
    this.gridLinesContainer = document.createElement('div');
    this.gridLinesContainer.className = 'timeline-grid-lines';

    // Create labels container
    this.labelsContainer = document.createElement('div');
    this.labelsContainer.className = 'timeline-grid-labels';

    this.container.appendChild(this.gridLinesContainer);
    this.container.appendChild(this.labelsContainer);
  }

  updateViewport(viewport: TimelineViewport): void {
    this.renderGrid(viewport);
  }

  private getZoomLevel(viewport: TimelineViewport): ZoomLevel {
    const { pixelsPerMillisecond, endDate, startDate } = viewport;

    // Define zoom thresholds (pixels per day)
    const viewPortMilliseconds = endDate - startDate;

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
          minorUnit: 'month',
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
          majorUnit: 'millennium',
          minorUnit: 'century',
          majorInterval: 1,
          minorInterval: 1
        },
      };
    }
  }

  private renderGrid(viewport: TimelineViewport): void {
    this.clearGrid();

    const linesFragment = document.createDocumentFragment();
    const labelsFragment = document.createDocumentFragment();

    const zoomLevel = this.getZoomLevel(viewport);
    const { gridConfig } = zoomLevel;
    const components = this.getGridComponents(viewport, gridConfig);

    components.forEach(component => {
      const line = document.createElement('div');
      line.className = `timeline-grid-line timeline-grid-line-${component.type}`;
      line.style.cssText = `left: ${component.x}px;`;
      linesFragment.appendChild(line);

      if (component.type === 'major' && component.label) {
        const label = document.createElement('div');
        label.className = 'timeline-grid-label';
        label.style.cssText = `left: ${component.x + 6}px;`;
        label.textContent = component.label;
        labelsFragment.appendChild(label);
      }
    });

    this.gridLinesContainer.appendChild(linesFragment);
    this.labelsContainer.appendChild(labelsFragment);

  }

  private clearGrid(): void {
    this.gridLinesContainer.innerHTML = '';
    this.labelsContainer.innerHTML = '';
  }

  private getGridComponents(viewport: TimelineViewport, config: TimeGridConfig): GridComponent[] {
    const gridComponents: GridComponent[] = [];
    const { startDate, endDate, pixelsPerMillisecond } = viewport;

    const gridAlignmentUnit = config.majorUnit

    let startGridLineDateTime = toEpochMillis(alignTime(fromEpochMillis(startDate), gridAlignmentUnit));

    let minorStartGridLineDateTime = startGridLineDateTime;
    let unit = config.minorUnit;
    let interval = config.minorInterval;
    while (minorStartGridLineDateTime <= endDate) {
      const x = (minorStartGridLineDateTime - startDate) * pixelsPerMillisecond;
      if (x >= 0 && x <= viewport.containerWidth) {
        gridComponents.push({
          x, unit, interval,
          ts: minorStartGridLineDateTime,
          type: 'minor',
          label: formatGridLabel(fromEpochMillis(minorStartGridLineDateTime), unit)
        })
      }

      minorStartGridLineDateTime = toEpochMillis(addInterval(fromEpochMillis(minorStartGridLineDateTime), interval, unit));
    }

    let majorStartGridLineDateTime = startGridLineDateTime;
    unit = config.majorUnit;
    interval = config.majorInterval;
    const majorStart = 0 - viewport.containerWidth * 0.2;
    const majorEnd = viewport.containerWidth * 1.2;
    while (majorStartGridLineDateTime <= endDate) {
      const x = (majorStartGridLineDateTime - startDate) * pixelsPerMillisecond;
      if (x >= majorStart && x <= majorEnd) {
        gridComponents.push({
          x, unit, interval,
          ts: majorStartGridLineDateTime,
          type: 'major',
          label: formatGridLabel(fromEpochMillis(majorStartGridLineDateTime), unit),
        });
      }

      majorStartGridLineDateTime = toEpochMillis(addInterval(fromEpochMillis(majorStartGridLineDateTime), interval, unit));
    }

    gridComponents.sort((a, b) => a.x - b.x);
    return gridComponents;
  }

  getHTMLElement(): HTMLElement {
    return this.container;
  }
}
