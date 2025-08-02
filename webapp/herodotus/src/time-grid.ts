/**
 * Time grid system with adaptive scaling for the timeline
 */

import type { TimelineViewport, TimeGridConfig, ZoomLevel } from './types.js';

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
    const { pixelsPerMillisecond } = this.viewport;
    
    // Define zoom thresholds (pixels per day)
    const pixelsPerDay = pixelsPerMillisecond * 24 * 60 * 60 * 1000;
    
    if (pixelsPerDay < 1) {
      // Very zoomed out - show years
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'year',
          minorUnit: 'month',
          majorInterval: 1,
          minorInterval: 3
        },
        showEventDetails: false
      };
    } else if (pixelsPerDay < 10) {
      // Zoomed out - show years and months
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'year',
          minorUnit: 'month',
          majorInterval: 1,
          minorInterval: 1
        },
        showEventDetails: false
      };
    } else if (pixelsPerDay < 50) {
      // Medium zoom - show months and days
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'month',
          minorUnit: 'day',
          majorInterval: 1,
          minorInterval: 7
        },
        showEventDetails: true
      };
    } else {
      // Zoomed in - show days and hours
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: 'day',
          minorUnit: 'hour',
          majorInterval: 1,
          minorInterval: 6
        },
        showEventDetails: true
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
    this.renderGridLines(gridConfig.minorUnit, gridConfig.minorInterval, 'minor');
    
    // Render labels
    this.renderLabels(gridConfig.majorUnit, gridConfig.majorInterval);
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
    }
    
    return d.getTime();
  }

  private getNextTime(currentTime: number, unit: string, interval: number): number {
    const date = new Date(currentTime);
    
    switch (unit) {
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
    }
    
    return date.getTime();
  }

  private formatLabel(date: Date, unit: string): string {
    switch (unit) {
      case 'year':
        return date.getFullYear().toString();
      case 'month':
        return date.toLocaleDateString('en-US', { year: 'numeric', month: 'short' });
      case 'day':
        return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      case 'hour':
        return date.toLocaleDateString('en-US', { 
          month: 'short', 
          day: 'numeric',
          hour: 'numeric'
        });
      default:
        return date.toLocaleDateString();
    }
  }

  getShowEventDetails(): boolean {
    return this.getZoomLevel().showEventDetails;
  }
}