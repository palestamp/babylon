/**
 * Event rendering with absolute positioning and responsive display
 */

import type {
  Event,
  TimelineViewport,
  EventPosition,
  EventClickHandler,
  EventId,
  RenderingType,
} from '@app/types';
import { TrackManager } from '@/app/components/timeline/track-manager';
import { generateBluePurpleRGBA, rgbaToString } from '@app/utils/colors';
import type { IViewportService } from '@app/utils/viewport-service.js';

const EVENT_TRACK_HEIGHT = 20;
const EVENT_TRACK_MARGIN = 6;
const MARKER_TRACK_HEIGHT = 16;
const MARKER_TRACK_MARGIN = 3;
const MIN_NUMBER_OF_MARKER_TRACKS = 4;


export class EventRenderer {
  // markers
  private markersContainer: HTMLElement;
  private markerElements: Map<EventId, HTMLElement> = new Map();

  // events
  private eventsContainer: HTMLElement;
  private scrollArea: HTMLElement;
  private eventsFragment: DocumentFragment;


  private events: Event[] = [];
  private overlayEvents: Event[] = [];
  private markerRenderEventIds: Set<EventId> = new Set();
  private eventElements: Map<EventId, HTMLElement> = new Map();
  private viewport: TimelineViewport;
  private visibleTimeBounds: { startTime: number; endTime: number } | null = null;
  private viewportService: IViewportService;

  // Event handlers
  private onEventClick: EventClickHandler | undefined;

  // Track management for event positioning
  private eventsTrackManager: TrackManager;
  private markersTrackManager: TrackManager;

  // Visual effects
  private highlights: EventId[];

  constructor(
    viewport: TimelineViewport,
    viewportService: IViewportService,
    handlers: {
      onEventClick: EventClickHandler | undefined;
    }
  ) {
    this.viewport = viewport;
    this.viewportService = viewportService;
    this.onEventClick = handlers?.onEventClick;

    // Initialize track managers with ViewportService dependency
    this.eventsTrackManager = new TrackManager(viewportService);
    this.markersTrackManager = new TrackManager(viewportService);

    this.markersContainer = document.createElement('div');
    this.markersContainer.className = 'timeline-markers';

    this.eventsContainer = document.createElement('div');
    this.eventsContainer.className = 'timeline-events';

    this.eventsFragment = document.createDocumentFragment();
    this.scrollArea = document.createElement('div');
    this.scrollArea.className = 'events-scroll-area';
    this.eventsContainer.appendChild(this.scrollArea);

    this.highlights = [];
  }

  public updateViewport(viewport: TimelineViewport): void {
    this.viewport = viewport;
    this.visibleTimeBounds = null; // Reset cache when viewport changes
    this.render();
  }

  public setOverlayEvents(events: Event[]): void {
    this.overlayEvents = events
    this.render();
  }

  public setEvents(events: Event[]): void {
    this.events = events;
    this.markerRenderEventIds = new Set(this.events.filter(e => e.renderingType === 'marker').map(e => e.id));
    this.render();
  }

  private merged(): Event[] {
    let k = this.events.concat(this.overlayEvents);
    let deduplicated = [...new Map(k.map(e => [e.id, e])).values()]
    let corrected = deduplicated.map((e) => {
      // Copy instead of changing the event: it belongs to the store
      const renderingType: RenderingType = this.markerRenderEventIds.has(e.id) ? 'marker' : 'event';
      return e.renderingType === renderingType ? e : { ...e, renderingType };
    })
    return corrected.toSorted(byStartTime)
  }

  public resetEventsPositioning(rerender: boolean): void {
    this.eventsTrackManager.clear(true);
    if (rerender) {
      this.render();
    }
  }

  private renderMarkers() {
    this.markersContainer.innerHTML = '';
    this.markerElements.clear();

    const events = this.merged().filter((event) => event.renderingType === 'marker').toSorted(byDuration(false));
    const positions = this.markersTrackManager
      .clear() // clear tracks
      .calculateEventPositionsV2(
        events,
        this.viewport,
      ).map(position => {
        position.trackIndex = flippedPosition(Math.max(MIN_NUMBER_OF_MARKER_TRACKS, this.markersTrackManager.totalTracks()), position.trackIndex);
        return position;
      });

    const positionsToRender = positions.filter((position) => this.shouldRenderPosition(position));
    const tracksCount = Math.max(MIN_NUMBER_OF_MARKER_TRACKS, this.markersTrackManager.totalTracks())
    const maxVisibleTrackAbsHeigh = tracksCount * (MARKER_TRACK_HEIGHT + MARKER_TRACK_MARGIN) + MARKER_TRACK_MARGIN + 3

    positionsToRender
      .forEach(position => this.renderMarkerAtPosition(position, maxVisibleTrackAbsHeigh));

    this.markersContainer.style.height = `${maxVisibleTrackAbsHeigh}px`;

    return { positions, maxVisibleTrackAbsHeigh };
  }

  private renderEvents(markersSectionHeight: number): void {
    this.scrollArea.innerHTML = '';
    this.eventElements.clear();

    // Apply early time-based culling to all events before partitioning
    const timeVisibleEvents = this.merged().filter(event => this.isEventTimeVisible(event));

    const [
      existingEvents = [],
      _ = [],
      newEvents = [],
    ] = partition(
      timeVisibleEvents,
      (event) => this.eventsTrackManager.hasTrackAssignment(event.id), // events with existing track assignments, assumed to be only of "continuous" type
      (event) => event.renderingType === 'marker', // marker events, skip them from track assignment
      (_) => true, // rest
    );

    const positions: EventPosition[] = [];

    // first clear and get positions of events which positions already
    // known from previous render cycle
    positions.push.apply(positions, this.eventsTrackManager
      .clear()
      .calculateEventPositionsV2(
        existingEvents,
        this.viewport,
      ));

    positions.push.apply(positions, this.eventsTrackManager
      .calculateEventPositionsV2(
        newEvents,
        this.viewport,
        event => event.type === 'continuous',
      ));

    // Render visible events
    positions
      .filter(position => this.shouldRenderPosition(position))
      .forEach(position => this.renderEventAtPosition(position, this.eventsTrackManager.totalTracks()));

    this.eventsContainer.style.paddingTop = `${markersSectionHeight + 30}px`;
  }

  private renderMarkerBackgrounds(markersPositions: EventPosition[]): void {
    markersPositions
      .forEach(position => this.renderEventAtPosition(position, this.eventsTrackManager.totalTracks()));
  }

  private render(): void {
    const { positions, maxVisibleTrackAbsHeigh } = this.renderMarkers();
    this.eventsFragment = document.createDocumentFragment();
    this.renderEvents(maxVisibleTrackAbsHeigh);
    this.renderMarkerBackgrounds(positions);
    this.addVisualEffects();
    this.scrollArea.appendChild(this.eventsFragment);
  }

  /**
   * Get visible time bounds with caching for more efficient culling
   * Cached per render cycle to avoid recalculation
   */
  private getVisibleTimeBounds(): { startTime: number; endTime: number } {
    if (this.visibleTimeBounds) {
      return this.visibleTimeBounds;
    }

    this.visibleTimeBounds = this.viewportService.calculateVisibleTimeBounds(this.viewport);
    return this.visibleTimeBounds;
  }

  /**
   * Fast time-based visibility check before expensive position calculations
   */
  private isEventTimeVisible(event: Event): boolean {
    const bounds = this.getVisibleTimeBounds();
    const eventStart = event.startTime;
    const eventEnd = event.endTime || event.startTime;

    return eventStart <= bounds.endTime && eventEnd >= bounds.startTime;
  }

  /**
   * Position-based visibility check (after position calculations)
   * This is the final filter for already calculated positions
   */
  private shouldRenderPosition(position: EventPosition): boolean {
    const { containerWidth } = this.viewport;
    const rightmostBound = containerWidth * 1.2;
    const leftmostBound = - 1 * containerWidth * 0.2;
    return position.x < rightmostBound && (position.x + position.width) > leftmostBound;
  }

  private renderMarkerAtPosition(position: EventPosition, markerContainerHeight: number): void {
    const { event } = position;

    if (event.renderingType !== 'marker') {
      return;
    }

    const element = this.renderBackgroundMarker(position, markerContainerHeight);
    this.addEventListeners(element, event);
    this.markersContainer.appendChild(element);
    this.markerElements.set(event.id, element);
  }

  private renderEventAtPosition(position: EventPosition, totalTracks: number): void {
    const { event } = position;

    let element: HTMLElement;

    switch (event.type) {
      case 'instant':
        element = this.renderInstantEvent(position);
        break;
      case 'continuous':
      default:
        // Use rendering_type to determine if this should render as background
        if (event.renderingType === 'marker') {
          element = this.renderBackgroundEvent(position, totalTracks);
        } else {
          element = this.renderContinuousEvent(position);
        }
        break;
    }

    this.addEventListeners(element, event);
    this.eventsFragment.appendChild(element);
    this.eventElements.set(event.id, element);
  }

  public highlightEvents(eventIds: EventId[]): void {
    this.highlights = eventIds;
    this.render();
  }

  private addVisualEffects(): void {
    this.highlights.forEach(eventId => {

      const eventElement = this.eventElements.get(eventId)
      if (eventElement) {
        eventElement.classList.add("timeline-event-highlight");
      }

      const markerElement = this.markerElements.get(eventId)
      if (markerElement) {
        markerElement.classList.add("timeline-marker-highlight");
      }
    })
  }

  private renderContinuousEvent(position: EventPosition): HTMLElement {
    const { event, x, width, trackIndex } = position;
    const y = trackIndex * (EVENT_TRACK_HEIGHT + EVENT_TRACK_MARGIN) + EVENT_TRACK_MARGIN;

    const element = document.createElement('div');
    element.className = `timeline-event timeline-event-type-continuous`;
    element.style.cssText = `
      transform: translateX(${x}px) translateY(${y}px);
      width: ${width}px;
      height: ${EVENT_TRACK_HEIGHT}px;
    `;

    element.title = `${event.title}`;

    const eventLabelElement = document.createElement('span');
    eventLabelElement.className = 'timeline-event-label';
    eventLabelElement.textContent = event.title;

    element.appendChild(eventLabelElement);

    if (x < 0) {
      eventLabelElement.classList.add("timeline-event-label-sticky");
      eventLabelElement.style.cssText = `position: sticky; left: ${-x}px;};`;
    }

    return element;
  }

  private renderInstantEvent(position: EventPosition): HTMLElement {
    const { event, x, trackIndex } = position;
    const y = trackIndex * (EVENT_TRACK_HEIGHT + EVENT_TRACK_MARGIN) + EVENT_TRACK_MARGIN;

    const container = document.createElement('div');
    container.className = 'timeline-event timeline-event-type-instant';
    container.style.cssText = `
      transform: translateX(${x}px) translateY(${y}px);
    `;
    container.title = `${event.title}`;

    const label = document.createElement('span');
    label.className = 'timeline-event-instant-label';
    label.textContent = event.title;

    container.appendChild(label);
    return container;
  }

  private renderBackgroundMarker(position: EventPosition, markerContainerHeight: number): HTMLElement {
    const { event, x, trackIndex, width } = position;
    const y = trackIndex * (MARKER_TRACK_HEIGHT + MARKER_TRACK_MARGIN) + MARKER_TRACK_MARGIN;

    const element = document.createElement('div');
    element.className = 'timeline-marker timeline-marker-type-continuous';
    element.style.cssText = `
      transform: translateX(${x}px) translateY(${y}px);
      width: ${width}px;
      height: ${markerContainerHeight - y}px;
      background-color: ${rgbaToString(generateBluePurpleRGBA(event.title), 0.2)};
    `;

    element.title = `${event.title}`;


    if (width < 60) {
      return element;
    }
    const label = document.createElement('span');
    label.className = 'timeline-marker-continuous-label';
    label.textContent = event.title;

    if (x < 0) {
      label.style.cssText = `position: sticky; left: ${-x}px;};`;
    }

    element.appendChild(label);
    return element;
  }

  private renderBackgroundEvent(position: EventPosition, totalTracks: number): HTMLElement {
    const { event, x, width } = position;
    const height = totalTracks * (EVENT_TRACK_HEIGHT + EVENT_TRACK_MARGIN) + EVENT_TRACK_MARGIN


    const element = document.createElement('div');
    element.className = 'timeline-event timeline-event-type-background';
    element.style.cssText = `
      transform: translateX(${x}px);
      top: 0px;
      width: ${width}px;
      height: ${height}px;
      min-height: calc(100%);
      background-color: ${rgbaToString(generateBluePurpleRGBA(event.title), 0.07)};
    `;

    element.title = `${event.title}`;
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

  getMarkersContainer(): HTMLElement {
    return this.markersContainer;
  }

  getScrollArea(): HTMLElement {
    return this.scrollArea
  }
}


function byDuration(asc: boolean = true): (a: Event, b: Event) => number {
  return (a: Event, b: Event): number => {

    const duration = (a.endTime! - a.startTime) - (b.endTime! - b.startTime);
    return asc ? duration : -1 * duration;
  }
}

function byStartTime(a: Event, b: Event): number {
    return a.startTime - b.startTime;
}


function partition<T>(
  items: T[],
  ...filters: Array<(item: T) => boolean>
): T[][] {
  const filterCount = filters.length;
  const results: T[][] = new Array(filterCount);

  // Pre-allocate arrays
  for (let i = 0; i < filterCount; i++) {
    results[i] = [];
  }

  // Use traditional for loop for better performance
  const itemCount = items.length;
  for (let i = 0; i < itemCount; i++) {
    const item = items[i]!;
    for (let j = 0; j < filterCount; j++) {
      if (filters[j]!(item)) {
        results[j]!.push(item);
        break; // First match wins - stop checking other filters
      }
    }
  }

  return results;
}

function flippedPosition(arrayLength: number, index: number): number {
  return arrayLength - 1 - index;
}
