/**
 * Main entry point for the timeline application
 */

import { TimelineContainer } from '@/app/components/timeline/timeline-container.js';
import { CollapsibleSidebar } from '@/app/components/collapsible-sidebar.js';
import { SearchBar } from '@/app/components/search-bar.js';
import { ApiClient } from '@app/utils/api-client.js';
import type { Event, EventFormData, RenderingType } from '@app/types';
import {
  createNavigationControls,
  confirmDelete,
  openEventDetails,
  openEventForm,
  showToast,
  withToasts
} from '@app/components/ui/index.js';
import type { ICanvasService, IEventService, ISavedSearchService, ISearchService } from '@app/services/index.js';
import { EventLoader, ServiceFactory } from '@app/services/index.js';
import {
  dispatch,
  Actions,
  useStateSelector,
  initializeStateManager,
  getStateManager
} from '@app/state/index.js';
import type { AppState } from '@app/state/index.js';

import '@styles/timeline.css'

class TimelineApp {
  private appContainer: HTMLElement | null = null;
  private timelineContainer: HTMLElement | null = null;
  private timeline: TimelineContainer | null = null;
  private sidebar: CollapsibleSidebar | null = null;
  private searchBar: SearchBar | null = null;
  private eventService: IEventService;
  private eventLoader: EventLoader;
  private searchService: ISearchService;
  private canvasService: ICanvasService;
  private savedSearchService: ISavedSearchService;
  private stateSubscriptions: (() => void)[] = [];

  constructor() {
    // Initialize state management
    initializeStateManager();
    const serviceFactory = new ServiceFactory(
      new ApiClient()
    );

    this.eventService = serviceFactory.createEventService();
    this.eventLoader = new EventLoader(this.eventService, error => dispatch(Actions.showErrorToast(error.message)));
    this.searchService = serviceFactory.createSearchService();
    this.canvasService = serviceFactory.createCanvasService();
    this.savedSearchService = serviceFactory.createSavedSearchService();

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => this.setup());
    } else {
      this.setup();
    }
  }

  private setup(): void {
    this.appContainer = document.getElementById('app')!;
    if (!this.appContainer) {
      console.error('Timeline container not found. Make sure element with id="app" exists.');
      return;
    }

    this.timelineContainer = document.getElementById('timeline')!;
    if (!this.timelineContainer) {
      console.error('Timeline container not found. Make sure element with id="timeline" exists.');
      return;
    }

    this.setupTimeline();
    this.setupSearchBar();
    this.addNavigationControls();
    this.setupSidebar();
    this.setupDefaultCanvas();

    this.setupStateSubscriptions();
    this.eventLoader.start();
  }

  private setupTimeline(): void {
    this.timeline = new TimelineContainer(this.timelineContainer!, {
      onEventClick: (event) => {
        this.showEventDetails(event);
      },
    });

  }

  private setupSearchBar(): void {
    this.searchBar = new SearchBar({
      parentContainer: this.appContainer!,
      onSearch: (query) => {
        withToasts(() => this.searchService.searchEvents(query)).catch(() => {});
      },
      onClear: () => this.searchService.clearSearch(),
      placeholder: 'Search events...',
      debounceMs: 300,
      savedSearchService: this.savedSearchService,
    });

    // Add to the header area (next to the Herodotus title)
    this.addSearchBarToHeader();
  }

  private addNavigationControls(): void {
    const controlsContainer = document.getElementById('navigation')!;

    const element = createNavigationControls({
      onTodayClick: () => this.timeline?.goToToday(),
      onAddEventClick: () => this.showAddEventDialog(),
      onResetPositionsClick: () => this.timeline?.resetEventsPositioning()
    });

    controlsContainer.appendChild(element);
  }

  private setupSidebar(): void {
    if (!this.appContainer) return;

    this.sidebar = new CollapsibleSidebar({
      parentContainer: this.appContainer,
      canvasService: this.canvasService,
      savedSearchService: this.savedSearchService,
      searchService: this.searchService,
      isVisible: true,
    });
  }

  private addSearchBarToHeader(): void {
    if (!this.searchBar) return;

    // Find the header container
    const headerContainer = document.getElementById('navigation');
    // Create a wrapper for the search bar positioned to the right
    const searchWrapper = document.createElement('div');
    searchWrapper.className = 'search-bar-wrapper';
    searchWrapper.style.cssText = ``;

    searchWrapper.appendChild(this.searchBar.getElement());
    headerContainer?.appendChild(searchWrapper);
  }

  private async setupDefaultCanvas(): Promise<void> {
    if (!this.appContainer) return;

    // Get default canvas ID from template data attribute
    const defaultCanvasId = this.appContainer.getAttribute('data-default-canvas-id');
    const canvasId = Number(defaultCanvasId);

    if (canvasId) {
      dispatch(Actions.canvas.select(canvasId));
    }
  }

  /**
   * Setup state management subscriptions
   */
  private setupStateSubscriptions(): void {
    // Subscribe to new toasts
    const toastsCleanup = useStateSelector(
      (state: AppState) => state.ui.latestToast,
      (toast) => {
        if (toast) {
          showToast({ message: toast.message, type: toast.type });
        }
      });

    // Store cleanup functions
    this.stateSubscriptions.push(
      toastsCleanup
    );
  }

  private showEventDetails(event: Event): void {
    const canvasId = getStateManager().getState().canvas.selectedId;

    openEventDetails(event, {
      onEdit: () => this.editEvent(event.id),
      onDelete: () => this.deleteEvent(event.id),
      ...(canvasId !== null && {
        onRenderingTypeChange: (renderingType: RenderingType) => {
          withToasts(() => this.eventService.setEventRenderingType(event.id, canvasId, renderingType)).catch(() => {});
        }
      })
    });
  }

  private showAddEventDialog(): void {
    openEventForm(async (formData: EventFormData) => {
      await withToasts(() => this.eventService.createEvent(formData), {
        pending: 'Creating event...',
        success: 'Event created successfully!'
      });
    });
  }

  private async editEvent(eventId: number): Promise<void> {
    const event = await withToasts(() => this.eventService.loadEvent(eventId)).catch(() => null);
    if (!event) return;

    openEventForm(async (formData: EventFormData) => {
      await withToasts(() => this.eventService.updateEvent(eventId, formData), {
        pending: 'Updating event...',
        success: 'Event updated successfully!'
      });
    }, event);
  }

  private async deleteEvent(eventId: number): Promise<void> {
    if (!await confirmDelete('Delete Event', 'Are you sure you want to delete this event? This action cannot be undone.')) return;

    await withToasts(() => this.eventService.deleteEvent(eventId), {
      pending: 'Deleting event...',
      success: 'Event deleted successfully!'
    }).catch(() => {});
  }

  public destroy(): void {
    // Clean up state subscriptions
    this.stateSubscriptions.forEach(cleanup => cleanup());
    this.stateSubscriptions = [];

    this.eventLoader.stop();
    this.timeline?.destroy();
    this.sidebar?.destroy();
    this.searchBar?.destroy();
    this.timeline = null;
    this.sidebar = null;
    this.searchBar = null;
    this.appContainer = null;
    this.timelineContainer = null;
  }
}

// Initialize the application when this module is loaded
const app = new TimelineApp();

// Make it globally available for debugging and modal interactions
Object.assign(window, { timelineApp: app, stateManager: getStateManager() });

// Export for use as a module
export default TimelineApp;
