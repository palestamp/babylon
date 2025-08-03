/**
 * Event rendering with absolute positioning and responsive display
 */

import type {
  Event,
  TimelineViewport,
  EventPosition,
  EventClickHandler,
  EventDoubleClickHandler
} from './types.js';

export class EventRenderer {
  private container: HTMLElement;
  private eventsContainer: HTMLElement;
  private events: Event[] = [];
  private eventElements: Map<number, HTMLElement> = new Map();
  private viewport: TimelineViewport;
  private showDetails: boolean = true;

  // Event handlers
  private onEventClick?: EventClickHandler;
  private onEventDoubleClick?: EventDoubleClickHandler;

  constructor(
    container: HTMLElement,
    viewport: TimelineViewport,
    handlers?: {
      onEventClick?: EventClickHandler;
      onEventDoubleClick?: EventDoubleClickHandler;
    }
  ) {
    this.container = container;
    this.viewport = viewport;
    this.onEventClick = handlers?.onEventClick;
    this.onEventDoubleClick = handlers?.onEventDoubleClick;

    this.initializeEventsContainer();
  }

  private initializeEventsContainer(): void {
    this.eventsContainer = document.createElement('div');
    this.eventsContainer.className = 'timeline-events';
    this.eventsContainer.style.cssText = `
      position: absolute;
      top: 40px; /* Leave space for grid labels */
      left: 0;
      width: 100%;
      height: calc(100% - 40px);
      z-index: 3;
    `;

    this.container.appendChild(this.eventsContainer);
  }

  updateViewport(viewport: TimelineViewport): void {
    this.viewport = viewport;
    this.renderEvents();
  }

  setShowDetails(showDetails: boolean): void {
    this.showDetails = showDetails;
    this.renderEvents();
  }

  setEvents(events: Event[]): void {
    this.events = events;
    this.renderEvents();
  }

  addEvent(event: Event): void {
    this.events.push(event);
    this.renderEvent(event);
  }

  updateEvent(updatedEvent: Event): void {
    const index = this.events.findIndex(e => e.id === updatedEvent.id);
    if (index !== -1) {
      this.events[index] = updatedEvent;
      this.removeEventElement(updatedEvent.id);
      this.renderEvent(updatedEvent);
    }
  }

  removeEvent(eventId: number): void {
    this.events = this.events.filter(e => e.id !== eventId);
    this.removeEventElement(eventId);
  }

  private removeEventElement(eventId: number): void {
    const element = this.eventElements.get(eventId);
    if (element) {
      element.remove();
      this.eventElements.delete(eventId);
    }
  }

  private renderEvents(): void {
    // Clear existing elements
    this.eventsContainer.innerHTML = '';
    this.eventElements.clear();

    // Arrange events to prevent overlaps
    const positions = this.calculateEventPositions();
    console.log(positions);
    // Render visible events
    positions.forEach(position => {
      if (this.isPositionVisible(position)) {
        this.renderEventAtPosition(position);
      }
    });
  }

  private renderEvent(event: Event): void {
    const position = this.calculateEventPosition(event);
    if (position && this.isPositionVisible(position)) {
      this.renderEventAtPosition(position);
    }
  }

  private calculateEventPositions(): EventPosition[] {
    const positions: EventPosition[] = [];
    const eventHeight = this.showDetails ? 80 : 20;
    const eventMargin = 4;
    const tracks: { endTime: number; y: number }[] = [];

    // Sort events by start time
    const sortedEvents = [...this.events].sort((a, b) =>
      new Date(a.start_timestamp).getTime() - new Date(b.start_timestamp).getTime()
    );

    sortedEvents.forEach(event => {
      const startTime = new Date(event.start_timestamp).getTime();
      const endTime = new Date(event.end_timestamp).getTime();
      const x = this.timeToPixel(startTime);
      const width = Math.max(this.timeToPixel(endTime) - x, this.showDetails ? 120 : 8);

      // Find available track
      let trackIndex = 0;
      while (trackIndex < tracks.length && tracks[trackIndex].endTime > startTime) {
        trackIndex++;
      }

      const y = trackIndex * (eventHeight + eventMargin);

      // Update or create track
      if (trackIndex < tracks.length) {
        tracks[trackIndex] = { endTime, y };
      } else {
        tracks.push({ endTime, y });
      }

      positions.push({
        x,
        y,
        width,
        height: eventHeight,
        event
      });
    });

    return positions;
  }

  private calculateEventPosition(event: Event): EventPosition | null {
    const startTime = new Date(event.start_timestamp).getTime();
    const endTime = new Date(event.end_timestamp).getTime();
    const x = this.timeToPixel(startTime);
    const width = Math.max(this.timeToPixel(endTime) - x, this.showDetails ? 120 : 8);
    const height = this.showDetails ? 80 : 20;

    return {
      x,
      y: 0, // Y position would need to be calculated considering other events
      width,
      height,
      event
    };
  }

  private timeToPixel(timestamp: number): number {
    const { startDate, pixelsPerMillisecond } = this.viewport;
    return (timestamp - startDate.getTime()) * pixelsPerMillisecond;
  }

  private isPositionVisible(position: EventPosition): boolean {
    const { containerWidth } = this.viewport;
    return position.x < containerWidth && (position.x + position.width) > 0;
  }

  private renderEventAtPosition(position: EventPosition): void {
    const { event, x, y, width, height } = position;

    const element = document.createElement('div');
    element.className = `timeline-event ${this.showDetails ? 'timeline-event-detailed' : 'timeline-event-compact'}`;
    element.style.cssText = `
      position: absolute;
      left: ${x}px;
      top: ${y}px;
      width: ${width}px;
      height: ${height}px;
      cursor: pointer;
      transition: transform 0.2s ease;
    `;

    // Create SVG candlestick
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.style.cssText = `
      width: 100%;
      height: 100%;
      overflow: visible;
      vertical-align: top;
    `;

    const lineThickness = 1;
    const sideLineHeight = 10;
    const color = '#383b3eff';
    const hoverColor = '#357abd';

    // Start vertical line
    const startLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    startLine.setAttribute('x1', (lineThickness / 2).toString());
    startLine.setAttribute('y1', ((height - sideLineHeight) / 2).toString());
    startLine.setAttribute('x2', (lineThickness / 2).toString());
    startLine.setAttribute('y2', ((height + sideLineHeight) / 2).toString());
    startLine.setAttribute('stroke', color);
    startLine.setAttribute('stroke-width', lineThickness.toString());
    startLine.setAttribute('stroke-linecap', 'butt');

    // End vertical line
    const endLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    endLine.setAttribute('x1', (width - lineThickness / 2).toString());
    endLine.setAttribute('y1', ((height - sideLineHeight) / 2).toString());
    endLine.setAttribute('x2', (width - lineThickness / 2).toString());
    endLine.setAttribute('y2', ((height + sideLineHeight) / 2).toString());
    endLine.setAttribute('stroke', color);
    endLine.setAttribute('stroke-width', lineThickness.toString());
    endLine.setAttribute('stroke-linecap', 'butt');

    // Horizontal connecting line (at center)
    const centerY = height / 2;
    const horizontalLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    horizontalLine.setAttribute('x1', '0');
    horizontalLine.setAttribute('y1', centerY.toString());
    horizontalLine.setAttribute('x2', width.toString());
    horizontalLine.setAttribute('y2', centerY.toString());
    horizontalLine.setAttribute('stroke', color);
    horizontalLine.setAttribute('stroke-width', lineThickness.toString());
    horizontalLine.setAttribute('stroke-linecap', 'butt');

    svg.appendChild(startLine);
    svg.appendChild(horizontalLine);
    svg.appendChild(endLine);
    element.appendChild(svg);

    // Add hover effects
    element.addEventListener('mouseenter', () => {
      startLine.setAttribute('stroke', hoverColor);
      endLine.setAttribute('stroke', hoverColor);
      horizontalLine.setAttribute('stroke', hoverColor);
    });

    element.addEventListener('mouseleave', () => {
      startLine.setAttribute('stroke', color);
      endLine.setAttribute('stroke', color);
      horizontalLine.setAttribute('stroke', color);
    });

    if (this.showDetails) {
      this.renderDetailedEvent(element, event);
    } else {
      this.renderCompactEvent(element, event);
    }

    // Add event listeners
    this.addEventListeners(element, event);

    this.eventsContainer.appendChild(element);
    this.eventElements.set(event.id, element);
  }

  private renderDetailedEvent(element: HTMLElement, event: Event): void {
    const title = document.createElement('div');
    title.className = 'timeline-event-title';
    title.style.cssText = `
      font-weight: 600;
      font-size: 14px;
      color: white;
      padding: 8px 10px 4px;
      line-height: 1.2;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    `;
    title.textContent = event.title;
    title.title = event.title; // Tooltip for long titles

    const description = document.createElement('div');
    description.className = 'timeline-event-description';
    description.style.cssText = `
      font-size: 12px;
      color: rgba(255, 255, 255, 0.9);
      padding: 0 10px 4px;
      line-height: 1.3;
      overflow: hidden;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
    `;
    description.textContent = event.description || '';

    const timeRange = document.createElement('div');
    timeRange.className = 'timeline-event-time';
    timeRange.style.cssText = `
      font-size: 11px;
      color: rgba(255, 255, 255, 0.8);
      padding: 0 10px 8px;
      font-weight: 500;
    `;

    const startDate = new Date(event.start_timestamp);
    const endDate = new Date(event.end_timestamp);
    timeRange.textContent = this.formatTimeRange(startDate, endDate);

    element.appendChild(title);
    element.appendChild(description);
    element.appendChild(timeRange);
  }

  private renderCompactEvent(element: HTMLElement, event: Event): void {
    const dot = document.createElement('div');
    dot.style.cssText = `
      width: 100%;
      height: 100%;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
    `;

    // Add a small indicator for events with descriptions
    if (event.description) {
      dot.style.border = '2px solid rgba(255, 255, 255, 0.8)';
    }

    element.appendChild(dot);
    element.title = `${event.title}\n${event.description || ''}`;
  }

  private formatTimeRange(start: Date, end: Date): string {
    const sameDay = start.toDateString() === end.toDateString();

    if (sameDay) {
      return `${start.toLocaleDateString()} ${start.toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit'
      })} - ${end.toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit'
      })}`;
    } else {
      return `${start.toLocaleDateString()} - ${end.toLocaleDateString()}`;
    }
  }

  private addEventListeners(element: HTMLElement, event: Event): void {
    let clickTimeout: number | undefined;

    element.addEventListener('click', (e) => {
      e.stopPropagation();

      if (clickTimeout) {
        // Double click
        clearTimeout(clickTimeout);
        clickTimeout = undefined;
        this.onEventDoubleClick?.(event);
      } else {
        // Single click (with delay to detect double click)
        clickTimeout = window.setTimeout(() => {
          clickTimeout = undefined;
          this.onEventClick?.(event);
        }, 300);
      }
    });
  }

  getEventsContainer(): HTMLElement {
    return this.eventsContainer;
  }
}