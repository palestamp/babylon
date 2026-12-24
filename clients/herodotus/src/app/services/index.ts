/**
 * Services module - Business logic and data management layer
 * Now integrated with centralized state management
 */

export * from './interfaces.js';
export * from './event-service.js';
export * from './event-loader.js';
export * from './service-error.js';
export * from './search-service.js';
export * from './canvas-service.js';
export * from './saved-search-service.js';

// Service factory for dependency injection
import type { ApiClient } from '@app/utils/api-client.js';
import type { IServiceFactory, IEventService, ISearchService, ICanvasService, ISavedSearchService } from './interfaces.js';
import { EventService } from './event-service.js';
import { ViewportService } from '@app/utils/viewport-service.js';
import { SearchService } from './search-service.js';
import { CanvasService } from './canvas-service.js';
import { SavedSearchService } from './saved-search-service.js';

export class ServiceFactory implements IServiceFactory {
  constructor(
    private apiClient: ApiClient
  ) { }

  createEventService(): IEventService {
    return new EventService(this.apiClient, new ViewportService());
  }

  createSearchService(): ISearchService {
    return new SearchService(this.apiClient);
  }

  createCanvasService(): ICanvasService {
    return new CanvasService(this.apiClient);
  }

  createSavedSearchService(): ISavedSearchService {
    return new SavedSearchService(this.apiClient);
  }
}
