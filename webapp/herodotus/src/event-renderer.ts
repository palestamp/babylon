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
import { TrackManager } from './track-manager.js';

export class EventRenderer {
  readonly trackHeight = 26;
  readonly trackMargin = 5;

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
    viewport: TimelineViewport,
    handlers: {
      onEventClick: EventClickHandler | undefined;
      onEventDoubleClick: EventDoubleClickHandler | undefined;
    }
  ) {
    this.viewport = viewport;
    this.onEventClick = handlers?.onEventClick;
    this.onEventDoubleClick = handlers?.onEventDoubleClick;

    this.eventsContainer = document.createElement('div');
    this.eventsContainer.className = 'timeline-events';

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
    this.renderEvents();
  }

  updateEvent(updatedEvent: Event): void {
    const index = this.events.findIndex(e => e.id === updatedEvent.id);
    if (index !== -1) {
      this.events[index] = updatedEvent;
      this.removeEventElement(updatedEvent.id);
      this.renderEvents();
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
      if (this.shouldRenderPosition(position)) {
        this.renderEventAtPosition(position);
      }
    });
  }

  private shouldRenderPosition(position: EventPosition): boolean {
    const { containerWidth } = this.viewport;
    const rightmostBound = containerWidth * 1.2;
    const leftmostBound = - 1 * containerWidth * 0.2;
    return position.x < rightmostBound && (position.x + position.width) > leftmostBound;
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

    let options = {
      eventType: "continuous",
      title: event.title,
    }
    if (width < 20) {
      options = { ...options, eventType: "shortened", title: '‎ ' }
    }

    const element = document.createElement('div');
    element.className = `timeline-event timeline-event-type-${options.eventType}`;
    element.style.cssText = `
      left: ${x}px;
      top: ${y}px;
      width: ${width}px;
      font-size: ${(height / 2) - 1}px;
      min-height: ${height / 2}px;
    `;

    element.title = `${event.title}\n${event.description || ''}`;

    const eventLabelElement = document.createElement('span');
    eventLabelElement.className = 'timeline-event-label';
    eventLabelElement.textContent = options.title;

    element.appendChild(eventLabelElement);

    if (x < 0) {
      eventLabelElement.style.cssText = `position: sticky; left: ${-x}px;};`;
    }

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

  getHTMLElement(): HTMLElement {
    return this.eventsContainer;
  }
}



