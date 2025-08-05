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
import { toEpochMilli } from './date-utils.js';
import { TrackManager } from './track-manager.js';

export class EventRenderer {
  readonly trackHeight = 24;
  readonly trackMargin = 5;


  private container: HTMLElement;
  private eventsContainer: HTMLElement;
  private scrollArea: HTMLElement;
  private events: Event[] = [];
  private eventElements: Map<number, HTMLElement> = new Map();
  private viewport: TimelineViewport;

  // Event handlers
  private onEventClick: EventClickHandler | undefined;
  private onEventDoubleClick: EventDoubleClickHandler | undefined;

  // Track management for event positioning
  private trackManager: TrackManager = new TrackManager();

  constructor(
    container: HTMLElement,
    viewport: TimelineViewport,
    handlers: {
      onEventClick: EventClickHandler | undefined;
      onEventDoubleClick: EventDoubleClickHandler | undefined;
    }
  ) {
    this.container = container;
    this.viewport = viewport;
    this.onEventClick = handlers?.onEventClick;
    this.onEventDoubleClick = handlers?.onEventDoubleClick;

    this.eventsContainer = document.createElement('div');
    this.eventsContainer.className = 'timeline-events';
    this.container.appendChild(this.eventsContainer);

    this.scrollArea = document.createElement('div');
    this.scrollArea.className = 'events-scroll-area';
    this.eventsContainer.appendChild(this.scrollArea);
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
    this.trackManager.removeEventAssignment(eventId);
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
    this.scrollArea.innerHTML = '';
    this.eventElements.clear();

    // Arrange events to prevent overlaps
    const positions = this.trackManager.calculateEventPositions(
      this.events,
      this.viewport,
      this.trackHeight,
      this.trackMargin
    );;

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

    // Use the larger of the two heights to ensure scrolling works when needed
    const scrollableHeight = Math.max(maxBottomY + paddingBottom, this.viewport.containerHeight);

    console.log('Scrollable height:', scrollableHeight);
    this.scrollArea.style.cssText = `height: ${scrollableHeight};`;
  }

  private renderEvent(event: Event): void {
    const position = this.calculateEventPosition(event);
    if (position && this.isPositionVisible(position)) {
      this.renderEventAtPosition(position);
    }
  }

  private calculateEventPosition(event: Event): EventPosition | null {
    const x = this.timeToPixel(event.startTime);
    const width = this.timeToPixel(event.endTime) - x;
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

    this.scrollArea.appendChild(element);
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
      letter-spacing: -0.15px;
      min-height: ${height / 2}px;
      color: var(--text-color);
      background-color: ${width < 20 ? 'var(--text-color)' : 'var(--background-main)'};
      text-align: left;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      pointer-events: none;
      border: 1px solid var(--text-color);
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
    return this.scrollArea;
  }
}



