/**
 * Main timeline container with zoom/pan functionality
 */

import type {
  Event,
  TimelineViewport,
  EventClickHandler,
} from '@app/types';
import { TimeGrid } from './time-grid';
import { EventRenderer } from './event-renderer';
import { selectCanvasContents } from '@app/services/event-loader.js';
import type { IViewportService } from '@app/utils/viewport-service.js';
import { ViewportService } from '@app/utils/viewport-service.js';
import { dispatch, Actions, useStateSelector } from '@app/state/index.js';
import type { AppState } from '@app/state/index.js';

export class TimelineContainer {
  private parent: HTMLElement;
  private timeGrid: TimeGrid;
  private eventRenderer: EventRenderer;
  private viewport: TimelineViewport;
  private viewportService: IViewportService;
  private stateSubscriptions: (() => void)[] = [];
  private listeners = new AbortController(); // Aborting removes every event listener

  // Pan state
  private isPanning: boolean = false;
  private lastPanX: number = 0;

  // Event handlers
  private onEventClick?: EventClickHandler;

  // Zoom configuration
  private readonly minZoom = 0.00000000001; // Very zoomed out
  private readonly maxZoom = 10;     // Very zoomed in
  private readonly zoomSensitivity = 0.05;

  constructor(
    parent: HTMLElement,
    handlers: {
      onEventClick: EventClickHandler;
    },
  ) {
    this.parent = parent;

    this.onEventClick = handlers.onEventClick;

    this.viewportService = new ViewportService();

    // Initialize viewport and dispatch to state
    this.viewport = this.viewportService.createInitialViewport(
      this.parent.offsetWidth || 800,
      this.parent.offsetHeight || 600
    );

    // Initialize state management
    dispatch(Actions.viewport.set(this.viewport));
    this.timeGrid = new TimeGrid();
    this.eventRenderer = new EventRenderer(this.viewport, this.viewportService, {
      onEventClick: this.onEventClick,
    });
    this.setupStateSubscriptions();

    const headerWrapper = document.createElement('div');
    headerWrapper.className = 'timeline-header-wrapper glass';

    headerWrapper.appendChild(this.timeGrid.getHTMLElement());
    headerWrapper.appendChild(this.eventRenderer.getMarkersContainer());
    this.parent.appendChild(headerWrapper);
    this.parent.appendChild(this.eventRenderer.getEventsContainer());

    this.updateComponents();
    this.setupEventListeners();
  }

  resetEventsPositioning(rerender: boolean = true): void {
    this.eventRenderer.resetEventsPositioning(rerender);
  }

  /**
   * Setup state management subscriptions
   */
  private setupStateSubscriptions(): void {
    // Subscribe to viewport changes
    const viewportCleanup = useStateSelector(
      (state: AppState) => state.viewport,
      (newViewport: TimelineViewport) => {
        if (newViewport === this.viewport) return;

        this.viewport = newViewport;
        this.updateComponents();
      }
    );

    // Subscribe to events changes
    const eventsCleanup = useStateSelector(
      (state: AppState) => state.events.items,
      (events: Event[]) => {
        this.eventRenderer.setEvents(events);
      }
    );

    // New contents are laid out from scratch once they load
    const contentsCleanup = useStateSelector(
      selectCanvasContents,
      () => this.resetEventsPositioning(false)
    );

    // Subscribe to panning state for UI feedback
    const panningCleanup = useStateSelector(
      (state: AppState) => state.ui.panningActive,
      (isPanning: boolean) => {
        this.parent.style.cursor = isPanning ? 'grabbing' : 'grab';
      }
    );

    const highlightsCleanup = useStateSelector(
      (state: AppState) => state.search.results,
      (events: Event[]) => {
        this.eventRenderer.setOverlayEvents(events);
        this.eventRenderer.highlightEvents(events.map(e => e.id));
      }
    );

    // Store cleanup functions
    this.stateSubscriptions.push(
      viewportCleanup,
      eventsCleanup,
      contentsCleanup,
      panningCleanup,
      highlightsCleanup,
    );
  }

  private setupEventListeners(): void {
    const { signal } = this.listeners;

    // Wheel zoom
    this.parent.addEventListener('wheel', this.handleWheel.bind(this), { passive: false, signal });

    // Pan with mouse
    this.parent.addEventListener('mousedown', this.handleMouseDown.bind(this), { signal });
    this.parent.addEventListener('mousemove', this.handleMouseMove.bind(this), { signal });
    this.parent.addEventListener('mouseup', this.handleMouseUp.bind(this), { signal });
    this.parent.addEventListener('mouseleave', this.handleMouseUp.bind(this), { signal });

    // Keyboard navigation
    document.addEventListener('keydown', this.handleKeyDown.bind(this), { signal });

    // Resize handling
    window.addEventListener('resize', this.handleResize.bind(this), { signal });
  }

  private handleWheel(event: WheelEvent): void {
    event.preventDefault();

    const { deltaX, deltaY } = event;
    const absDeltaX = Math.abs(deltaX);
    const absDeltaY = Math.abs(deltaY);

    // Check if Shift is pressed for zooming
    if (event.shiftKey && absDeltaY > 0) {
      // Handle zoom with Shift+wheel
      const zoomFactor = deltaY > 0 ? (1 - this.zoomSensitivity) : (1 + this.zoomSensitivity);

      // Always calculate position relative to container, not event.target
      const rect = this.parent.getBoundingClientRect();
      const mouseX = event.clientX - rect.left;

      this.zoomAtPoint(zoomFactor, mouseX);
      return;
    }

    // Determine if this is primarily a vertical or horizontal scroll
    const isVerticalScroll = absDeltaY > absDeltaX;
    const isHorizontalScroll = absDeltaX > absDeltaY;

    if (isVerticalScroll) {
      // Handle vertical scrolling - scroll the events container
      this.handleVerticalScroll(deltaY);
    } else if (isHorizontalScroll) {
      // Handle horizontal scrolling - pan the timeline
      this.handleHorizontalScroll(deltaX);
    } else if (absDeltaY > 0) {
      // Default to vertical scrolling if deltas are equal and there's vertical movement
      this.handleVerticalScroll(deltaY);
    } else if (absDeltaX > 0) {
      // Default to horizontal panning if there's only horizontal movement
      this.handleHorizontalScroll(deltaX);
    }
    // If both deltas are 0, do nothing
  }

  private handleVerticalScroll(deltaY: number): void {
    // Get the events container for scrolling
    const eventsContainer = this.eventRenderer.getEventsContainer();

    if (eventsContainer) {
      // Apply vertical scroll to the events container
      const scrollSensitivity = 1; // Adjust this value to control scroll speed
      const scrollAmount = deltaY * scrollSensitivity;

      // Scroll the events container
      eventsContainer.scrollTop += scrollAmount;
    }
  }

  private handleHorizontalScroll(deltaX: number): void {
    // Convert horizontal scroll to timeline panning
    const panSensitivity = 1.2; // Adjust this value to control pan speed
    const panAmount = deltaX * panSensitivity;

    // Use existing pan functionality
    this.panBy(panAmount);
  }

  private zoomAtPoint(factor: number, centerX: number): void {
    // Dispatch zoom action to state management
    dispatch(Actions.viewport.zoom(
      factor,
      centerX,
      { min: this.minZoom, max: this.maxZoom }
    ));
  }

  private handleMouseDown(event: MouseEvent): void {
    if (event.button !== 0) return; // Only left mouse button

    this.isPanning = true;
    this.lastPanX = event.clientX;

    dispatch(Actions.ui.panningStart());

    event.preventDefault();
  }

  private handleMouseMove(event: MouseEvent): void {
    if (!this.isPanning) return;

    const deltaX = event.clientX - this.lastPanX;
    this.panBy(-deltaX); // Negative because we want to move the timeline opposite to cursor

    this.lastPanX = event.clientX;
  }

  private handleMouseUp(): void {
    if (!this.isPanning) return;

    this.isPanning = false;

    // Dispatch panning end state
    dispatch(Actions.ui.panningEnd());
  }

  private handleKeyDown(event: KeyboardEvent): void {
    // The listener is on the document, so leave keys typed into form fields alone
    if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable]')) {
      return;
    }

    switch (event.key) {
      case '+':
      case '=':
        event.preventDefault();
        const zoomInViewport = this.viewportService.calculateKeyboardZoom(
          this.viewport,
          'in',
          { min: this.minZoom, max: this.maxZoom }
        );
        dispatch(Actions.viewport.set(zoomInViewport));
        break;
      case '-':
        event.preventDefault();
        const zoomOutViewport = this.viewportService.calculateKeyboardZoom(
          this.viewport,
          'out',
          { min: this.minZoom, max: this.maxZoom }
        );
        dispatch(Actions.viewport.set(zoomOutViewport));
        break;
    }
  }

  private handleResize(): void {
    const newWidth = this.parent.offsetWidth;
    const newHeight = this.parent.offsetHeight;

    // Dispatch resize action to state management
    dispatch(Actions.viewport.resize(newWidth, newHeight));
  }

  private panBy(deltaPixels: number): void {
    // Dispatch pan action to state management
    dispatch(Actions.viewport.pan(deltaPixels));
  }

  private updateComponents(): void {
    this.timeGrid.updateViewport(this.viewport);
    this.eventRenderer.updateViewport(this.viewport);
  }

  // Public API methods
  public goToToday(): void {
    const newViewport = this.viewportService.calculateGoToToday(this.viewport);
    dispatch(Actions.viewport.set(newViewport));
  }

  public destroy(): void {
    // Clean up state subscriptions
    this.stateSubscriptions.forEach(cleanup => cleanup());
    this.stateSubscriptions = [];

    // Clean up event listeners
    this.listeners.abort();

    // Clear container
    this.parent.innerHTML = '';
  }
}
