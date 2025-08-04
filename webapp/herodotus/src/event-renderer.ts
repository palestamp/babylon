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
import { parseISOString, toEpochMilli } from './date-utils.js';

export class EventRenderer {
  readonly trackHeight = 20;
  readonly trackMargin = 4;


  private container: HTMLElement;
  private eventsContainer: HTMLElement;
  private events: Event[] = [];
  private eventElements: Map<number, HTMLElement> = new Map();
  private viewport: TimelineViewport;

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
      overflow-x: hidden;
      overflow-y: auto;
      z-index: 3;
    `;

    this.container.appendChild(this.eventsContainer);
  }

  updateViewport(viewport: TimelineViewport): void {
    this.viewport = viewport;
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
    
    // Update container height based on track usage
    this.updateEventsContainerHeight(positions);
    
    // Render visible events
    positions.forEach(position => {
      if (this.isPositionVisible(position)) {
        this.renderEventAtPosition(position);
      }
    });
  }

  private updateEventsContainerHeight(positions: EventPosition[]): void {
    if (positions.length === 0) {
      // No events, use minimum height
      return;
    }

    // Find the maximum Y position + height to determine required container height
    const maxBottomY = positions.reduce((max, pos) => {
      return Math.max(max, pos.y + pos.height);
    }, 0);

    // Add some padding at the bottom
    const paddingBottom = 20;
    const requiredHeight = maxBottomY + paddingBottom;

    // Get the available height from the parent container
    const containerHeight = this.viewport.containerHeight - 40; // 40px for grid labels
    
    // Use the larger of the two heights to ensure scrolling works when needed
    const finalHeight = Math.max(requiredHeight, containerHeight);

    // Create a scrollable content area within the events container
    const scrollableHeight = `${finalHeight}px`;
    
    // Update the container to have a defined scrollable area
    this.eventsContainer.style.height = `calc(100% - 40px)`;
    
    // Set the scroll area by creating an inner container if needed
    if (!this.eventsContainer.querySelector('.events-scroll-area')) {
      const scrollArea = document.createElement('div');
      scrollArea.className = 'events-scroll-area';
      scrollArea.style.cssText = `
        position: relative;
        width: 100%;
        height: ${scrollableHeight};
        min-height: 100%;
      `;
      
      // Move all existing children to the scroll area
      while (this.eventsContainer.firstChild) {
        scrollArea.appendChild(this.eventsContainer.firstChild);
      }
      
      this.eventsContainer.appendChild(scrollArea);
    } else {
      // Update existing scroll area height
      const scrollArea = this.eventsContainer.querySelector('.events-scroll-area') as HTMLElement;
      scrollArea.style.height = scrollableHeight;
    }
  }

  private renderEvent(event: Event): void {
    const position = this.calculateEventPosition(event);
    if (position && this.isPositionVisible(position)) {
      this.renderEventAtPosition(position);
    }
  }

  private calculateEventPositions(): EventPosition[] {
    const positions: EventPosition[] = [];
    const eventHeight = this.trackHeight;
    const eventMargin = this.trackMargin;
    const tracks: { endTime: number; y: number }[] = [];

    // Sort events by start time
    const sortedEvents = [...this.events].sort((a, b) => {
      const aStart = toEpochMilli(parseISOString(a.start_timestamp));
      const bStart = toEpochMilli(parseISOString(b.start_timestamp));
      return aStart - bStart;
    });

    sortedEvents.forEach(event => {
      const startDateTime = parseISOString(event.start_timestamp);
      const endDateTime = parseISOString(event.end_timestamp);
      const startTime = toEpochMilli(startDateTime);
      const endTime = toEpochMilli(endDateTime);
      const x = this.timeToPixel(startTime);
      const width = this.timeToPixel(endTime) - x;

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

    console.log('Event positions:', positions);

    return positions;
  }

  private calculateEventPosition(event: Event): EventPosition | null {
    const startDateTime = parseISOString(event.start_timestamp);
    const endDateTime = parseISOString(event.end_timestamp);
    const startTime = toEpochMilli(startDateTime);
    const endTime = toEpochMilli(endDateTime);
    const x = this.timeToPixel(startTime);
    const width = this.timeToPixel(endTime) - x;
    const height = this.trackHeight;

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
    return (timestamp - toEpochMilli(startDate)) * pixelsPerMillisecond;
  }

  private isPositionVisible(position: EventPosition): boolean {
    const { containerWidth } = this.viewport;
    return position.x < containerWidth && (position.x + position.width) > 0;
  }

  private renderEventAtPosition(position: EventPosition): void {
    const { event, width, } = position;

    if (width < 2) {
      return; // do not render events that are that small
    }
    const element = this.renderEventAsLine(position);
    this.addEventListeners(element, event);

    // Append to scroll area if it exists, otherwise to events container directly
    const scrollArea = this.eventsContainer.querySelector('.events-scroll-area') as HTMLElement;
    const targetContainer = scrollArea || this.eventsContainer;
    
    targetContainer.appendChild(element);
    this.eventElements.set(event.id, element);
  }

  private renderEventAsLine(position: EventPosition): HTMLElement {
    const { event, x, y, width, height } = position;

    const element = document.createElement('div');
    element.className = `timeline-event`;
    element.style.cssText = `
      position: absolute;
      left: ${x}px;
      top: ${y}px;
      width: ${width}px;
      height: ${height}px;
      cursor: pointer;
    `;


    const titleDiv = document.createElement('div');
    titleDiv.className = 'event-title';
    titleDiv.textContent = width > 20 ? event.title : '‎ ';
    titleDiv.style.cssText = `
      width: ${width}px;
      font-size: ${height / 2}px;
      min-height: ${height / 2}px;
      color: #383b3eff;
      background-color: ${width < 20 ? '#383b3eff' : '#fff'};
      text-align: left;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      pointer-events: none;
      border: 1px solid #383b3eff;
      padding-left: 3px;
    `;
    element.appendChild(titleDiv);

    element.title = `${event.title}\n${event.description || ''}`;

    return element;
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

  // Get the scrollable area within the events container for direct scroll control
  getScrollableArea(): HTMLElement {
    const scrollArea = this.eventsContainer.querySelector('.events-scroll-area') as HTMLElement;
    return scrollArea || this.eventsContainer;
  }
}