/**
 * Main timeline container with zoom/pan functionality
 */

import type {
  Event,
  TimelineViewport,
  EventClickHandler,
  EventDoubleClickHandler,
  ViewportChangeHandler
} from './types.js';
import { TimeGrid } from './time-grid.js';
import { EventRenderer } from './event-renderer.js';
import { ApiClient } from './api-client.js';

export class TimelineContainer {
  private container: HTMLElement;
  private timeGrid: TimeGrid;
  private eventRenderer: EventRenderer;
  private apiClient: ApiClient;
  private viewport: TimelineViewport;

  // Pan state
  private isPanning: boolean = false;
  private lastPanX: number = 0;
  private panStartX: number = 0;

  // Event handlers
  private onViewportChange?: ViewportChangeHandler;
  private onEventClick?: EventClickHandler;
  private onEventDoubleClick?: EventDoubleClickHandler;

  // API loading debouncing
  private apiLoadTimeout?: number;
  private readonly DEBOUNCE_DELAY = 300; // milliseconds

  // Zoom configuration
  private readonly minZoom = 0.000000000000001; // Very zoomed out
  private readonly maxZoom = 10;     // Very zoomed in
  private readonly zoomSensitivity = 0.001;

  constructor(
    container: HTMLElement,
    handlers?: {
      onViewportChange?: ViewportChangeHandler;
      onEventClick?: EventClickHandler;
      onEventDoubleClick?: EventDoubleClickHandler;
    }
  ) {
    this.container = container;
    this.onViewportChange = handlers?.onViewportChange;
    this.onEventClick = handlers?.onEventClick;
    this.onEventDoubleClick = handlers?.onEventDoubleClick;

    this.apiClient = new ApiClient();
    this.viewport = this.createInitialViewport();

    this.initializeContainer();
    this.initializeComponents();
    this.setupEventListeners();
    this.loadInitialEvents();
  }

  private createInitialViewport(): TimelineViewport {
    const now = new Date();
    const oneYear = 365 * 24 * 60 * 60 * 1000;
    const containerWidth = this.container.offsetWidth || 800;
    const timeRange = 2 * oneYear; // 2 years total

    return {
      startDate: new Date(now.getTime() - oneYear),
      endDate: new Date(now.getTime() + oneYear),
      pixelsPerMillisecond: containerWidth / timeRange,
      containerWidth,
      containerHeight: this.container.offsetHeight || 600
    };
  }

  private initializeContainer(): void {
    this.container.style.cssText = `
      position: relative;
      width: 100%;
      height: 600px;
      overflow: hidden;
      background: #fafafa;
      border: 1px solid #e0e0e0;
      border-radius: 8px;
      cursor: grab;
      user-select: none;
    `;

    // Add loading indicator
    const loadingIndicator = document.createElement('div');
    loadingIndicator.className = 'timeline-loading';
    loadingIndicator.style.cssText = `
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      color: #666;
      font-size: 14px;
      z-index: 10;
    `;
    loadingIndicator.textContent = 'Loading timeline...';
    this.container.appendChild(loadingIndicator);
  }

  private initializeComponents(): void {
    this.timeGrid = new TimeGrid(this.container);
    this.eventRenderer = new EventRenderer(this.container, this.viewport, {
      onEventClick: this.onEventClick,
      onEventDoubleClick: this.onEventDoubleClick
    });

    this.updateComponents();
  }

  private setupEventListeners(): void {
    // Wheel zoom
    this.container.addEventListener('wheel', this.handleWheel.bind(this), { passive: false });

    // Pan with mouse
    this.container.addEventListener('mousedown', this.handleMouseDown.bind(this));
    this.container.addEventListener('mousemove', this.handleMouseMove.bind(this));
    this.container.addEventListener('mouseup', this.handleMouseUp.bind(this));
    this.container.addEventListener('mouseleave', this.handleMouseUp.bind(this));

    // Touch support for mobile
    this.container.addEventListener('touchstart', this.handleTouchStart.bind(this), { passive: false });
    this.container.addEventListener('touchmove', this.handleTouchMove.bind(this), { passive: false });
    this.container.addEventListener('touchend', this.handleTouchEnd.bind(this));

    // Keyboard navigation
    document.addEventListener('keydown', this.handleKeyDown.bind(this));

    // Resize handling
    window.addEventListener('resize', this.handleResize.bind(this));

    // Context menu for adding events
    this.container.addEventListener('contextmenu', this.handleContextMenu.bind(this));
  }

  private handleWheel(event: WheelEvent): void {
    event.preventDefault();

    const zoomFactor = event.deltaY > 0 ? 0.9 : 1.1;
    const mouseX = event.offsetX;

    this.zoomAtPoint(zoomFactor, mouseX);
  }

  private zoomAtPoint(factor: number, centerX: number): void {
    const { startDate, endDate, pixelsPerMillisecond, containerWidth } = this.viewport;

    // Calculate the time at the center point
    const timelineStart = startDate.getTime();
    const centerTime = timelineStart + (centerX / pixelsPerMillisecond);

    // Calculate new time range
    const currentTimeRange = endDate.getTime() - startDate.getTime();
    const newTimeRange = currentTimeRange / factor;

    // Calculate new pixelsPerMillisecond based on the new time range
    const newPixelsPerMs = containerWidth / newTimeRange;

    // Apply zoom limits
    const clampedPixelsPerMs = Math.max(this.minZoom, Math.min(this.maxZoom, newPixelsPerMs));

    if (clampedPixelsPerMs === pixelsPerMillisecond) return; // No change

    // Recalculate time range if clamped
    const finalTimeRange = containerWidth / clampedPixelsPerMs;
    const centerRatio = centerX / containerWidth;

    const newStartTime = centerTime - (finalTimeRange * centerRatio);
    const newEndTime = newStartTime + finalTimeRange;

    this.updateViewport({
      ...this.viewport,
      startDate: new Date(newStartTime),
      endDate: new Date(newEndTime),
      pixelsPerMillisecond: clampedPixelsPerMs
    });
  }

  private handleMouseDown(event: MouseEvent): void {
    if (event.button !== 0) return; // Only left mouse button

    this.isPanning = true;
    this.panStartX = event.clientX;
    this.lastPanX = event.clientX;
    this.container.style.cursor = 'grabbing';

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
    this.container.style.cursor = 'grab';
  }

  private handleTouchStart(event: TouchEvent): void {
    if (event.touches.length !== 1) return;

    event.preventDefault();
    const touch = event.touches[0];
    this.isPanning = true;
    this.panStartX = touch.clientX;
    this.lastPanX = touch.clientX;
  }

  private handleTouchMove(event: TouchEvent): void {
    if (!this.isPanning || event.touches.length !== 1) return;

    event.preventDefault();
    const touch = event.touches[0];
    const deltaX = touch.clientX - this.lastPanX;
    this.panBy(-deltaX);

    this.lastPanX = touch.clientX;
  }

  private handleTouchEnd(): void {
    this.isPanning = false;
  }

  private handleKeyDown(event: KeyboardEvent): void {
    console.log("handleKeyDown");
    const { containerWidth } = this.viewport;
    const panAmount = containerWidth * 0.1; // 10% of viewport

    switch (event.key) {
      case 'ArrowLeft':
        event.preventDefault();
        this.panBy(-panAmount);
        break;
      case 'ArrowRight':
        event.preventDefault();
        this.panBy(panAmount);
        break;
      case '+':
      case '=':
        event.preventDefault();
        this.zoomAtPoint(1.2, containerWidth / 2);
        break;
      case '-':
        event.preventDefault();
        this.zoomAtPoint(0.8, containerWidth / 2);
        break;
    }
  }

  private handleResize(): void {
    const newWidth = this.container.offsetWidth;
    const newHeight = this.container.offsetHeight;

    this.updateViewport({
      ...this.viewport,
      containerWidth: newWidth,
      containerHeight: newHeight
    });
  }

  private handleContextMenu(event: MouseEvent): void {
    event.preventDefault();

    // Calculate the time at the click position
    const clickX = event.offsetX;
    const { startDate, pixelsPerMillisecond } = this.viewport;
    const clickTime = new Date(startDate.getTime() + (clickX / pixelsPerMillisecond));

    // Trigger add event at this time (to be handled by parent component)
    this.container.dispatchEvent(new CustomEvent('addEventAt', {
      detail: { time: clickTime, x: clickX, y: event.offsetY }
    }));
  }

  private panBy(deltaPixels: number): void {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const deltaTime = deltaPixels / pixelsPerMillisecond;

    const newStartTime = startDate.getTime() + deltaTime;
    const newEndTime = endDate.getTime() + deltaTime;

    this.updateViewport({
      ...this.viewport,
      startDate: new Date(newStartTime),
      endDate: new Date(newEndTime)
    });
  }

  private updateViewport(newViewport: TimelineViewport): void {
    this.viewport = newViewport;
    this.updateComponents();
    this.onViewportChange?.(this.viewport);

    // Load events for new viewport after debounce delay
    this.debouncedLoadEvents();
  }

  private updateComponents(): void {
    this.timeGrid.updateViewport(this.viewport);
    this.eventRenderer.updateViewport(this.viewport);
  }

  private async loadInitialEvents(): Promise<void> {
    try {
      console.log('Loading initial events...');
      await this.loadEventsForViewport();
      console.log('Events loaded successfully');

      // Remove loading indicator
      const loadingIndicator = this.container.querySelector('.timeline-loading');
      if (loadingIndicator) {
        loadingIndicator.remove();
        console.log('Loading indicator removed');
      } else {
        console.warn('Loading indicator not found');
      }
    } catch (error) {
      console.error('Failed to load initial events:', error);
      this.showError('Failed to load timeline events');

      // Still remove loading indicator on error
      const loadingIndicator = this.container.querySelector('.timeline-loading');
      loadingIndicator?.remove();
    }
  }

  private async loadEventsForViewport(): Promise<void> {
    try {
      const events = await this.apiClient.getEventsInRange(
        this.viewport.startDate,
        this.viewport.endDate
      );
      this.eventRenderer.setEvents(events);
    } catch (error) {
      console.error('Failed to load events for viewport:', error);
    }
  }

  private debouncedLoadEvents(): void {
    // Clear any existing timeout
    if (this.apiLoadTimeout) {
      clearTimeout(this.apiLoadTimeout);
    }

    // Set new timeout to load events after delay
    this.apiLoadTimeout = window.setTimeout(() => {
      this.loadEventsForViewport();
      this.apiLoadTimeout = undefined;
    }, this.DEBOUNCE_DELAY);
  }

  private showError(message: string): void {
    const errorIndicator = document.createElement('div');
    errorIndicator.className = 'timeline-error';
    errorIndicator.style.cssText = `
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      color: #d32f2f;
      font-size: 14px;
      text-align: center;
      z-index: 10;
    `;
    errorIndicator.textContent = message;
    this.container.appendChild(errorIndicator);

    // Remove after 5 seconds
    setTimeout(() => errorIndicator.remove(), 5000);
  }

  // Public API methods
  public goToToday(): void {
    const now = new Date();
    const oneDay = 24 * 60 * 60 * 1000;
    const timeRange = 2 * oneDay; // 2 days total
    const pixelsPerMs = this.viewport.containerWidth / timeRange;

    this.updateViewport({
      ...this.viewport,
      startDate: new Date(now.getTime() - oneDay),
      endDate: new Date(now.getTime() + oneDay),
      pixelsPerMillisecond: Math.max(this.minZoom, Math.min(this.maxZoom, pixelsPerMs))
    });
  }

  public goToDateRange(startDate: Date, endDate: Date): void {
    const timeRange = endDate.getTime() - startDate.getTime();
    const pixelsPerMs = this.viewport.containerWidth / timeRange;

    this.updateViewport({
      ...this.viewport,
      startDate,
      endDate,
      pixelsPerMillisecond: Math.max(this.minZoom, Math.min(this.maxZoom, pixelsPerMs))
    });
  }

  public addEvent(event: Event): void {
    this.eventRenderer.addEvent(event);
  }

  public updateEvent(event: Event): void {
    this.eventRenderer.updateEvent(event);
  }

  public removeEvent(eventId: number): void {
    this.eventRenderer.removeEvent(eventId);
  }

  public getViewport(): TimelineViewport {
    return { ...this.viewport };
  }

  public getApiClient(): ApiClient {
    return this.apiClient;
  }

  public destroy(): void {
    // Clean up pending API load timeout
    if (this.apiLoadTimeout) {
      clearTimeout(this.apiLoadTimeout);
      this.apiLoadTimeout = undefined;
    }

    // Clean up event listeners
    this.container.removeEventListener('wheel', this.handleWheel.bind(this));
    // ... remove other listeners

    // Clear container
    this.container.innerHTML = '';
  }
}