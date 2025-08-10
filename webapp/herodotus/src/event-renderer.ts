/**
 * Event rendering with absolute positioning and responsive display
 */

import type {
  Event,
  TimelineViewport,
  EventPosition,
  EventClickHandler,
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

  // Track management for event positioning
  private trackManager: TrackManager = new TrackManager();

  constructor(
    viewport: TimelineViewport,
    handlers: {
      onEventClick: EventClickHandler | undefined;
    }
  ) {
    this.viewport = viewport;
    this.onEventClick = handlers?.onEventClick;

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

  private renderEventAtPosition(position: EventPosition): void {
    const { event } = position;

    let element: HTMLElement;

    switch (event.eventType) {
      case 'instant':
        element = this.renderInstantEvent(position);
        break;
      case 'background':
        element = this.renderBackgroundEvent(position);
        break;
      case 'continuous':
      default:
        element = this.renderContinuousEvent(position);
        break;
    }

    this.addEventListeners(element, event);
    this.scrollArea.appendChild(element);
    this.eventElements.set(event.id, element);
  }

  private renderContinuousEvent(position: EventPosition): HTMLElement {
    const { event, x, y, width, height } = position;

    let options = {
      eventType: "continuous",
      title: event.title,
    }
    if (width < 20) {
      options = {
        ...options,
        eventType: "shortened",
        title: '‎ ',
      }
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

  private renderInstantEvent(position: EventPosition): HTMLElement {
    const { event, x, y, width } = position;

    const element = document.createElement('div');
    element.className = 'timeline-event timeline-event-type-instant';
    const radiusPx = 2.5;
    const topCoordPx = y + ((this.trackHeight) / 2) - (radiusPx * 2) - 1;
    element.style.cssText = `
      left: ${x - radiusPx}px;
      top: ${topCoordPx}px;
      width: ${radiusPx * 2}px;
      height: ${radiusPx * 2}px;
      border-radius: 50%;
    `;

    element.title = `${event.title}\n${event.description || ''}`;
    return element;
  }

  private renderBackgroundEvent(position: EventPosition): HTMLElement {
    const { event, x, width } = position;

    const element = document.createElement('div');
    element.className = 'timeline-event timeline-event-type-background';
    element.style.cssText = `
      left: ${x}px;
      top: 0px;
      width: ${width}px;
      height: 100%;
    `;

    element.title = `${event.title}\n${event.description || ''}`;

    const label = document.createElement('span');
    label.className = 'timeline-event-background-label';
    label.textContent = event.title;
    label.style.cssText = `
      position: absolute;
      left: 10px;
      top: 20px;
    `;

    element.appendChild(label);
    return element;
  }

  private addEventListeners(element: HTMLElement, event: Event): void {
    element.addEventListener('click', (e) => {
      e.stopPropagation();
      this.onEventClick?.(event);
    });
  }

  getEventsContainer(): HTMLElement {
    return this.eventsContainer;
  }

  getScrollArea(): HTMLElement {
    return this.scrollArea
  }
}
