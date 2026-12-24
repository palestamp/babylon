/**
 * SavedSearch Service - loads and changes saved searches, and keeps the store in step
 */

import type { SavedSearch, SavedSearchCreateRequest, SavedSearchUpdateRequest } from '@app/types';
import type { ISavedSearchService } from './interfaces.js';
import type { ApiClient } from '@app/utils/api-client.js';
import { ServiceError } from './service-error.js';
import { dispatch, Actions } from '@app/state/index.js';

export class SavedSearchService implements ISavedSearchService {
  constructor(private apiClient: ApiClient) { }

  async createSavedSearch(savedSearchData: SavedSearchCreateRequest): Promise<SavedSearch> {
    try {
      const savedSearch = await this.apiClient.createSavedSearch(savedSearchData);
      dispatch(Actions.savedSearch.add(savedSearch));
      return savedSearch;
    } catch (error) {
      throw new ServiceError('Failed to create saved search', error);
    }
  }

  async updateSavedSearch(savedSearchId: number, savedSearchData: SavedSearchUpdateRequest): Promise<SavedSearch> {
    try {
      const savedSearch = await this.apiClient.updateSavedSearch(savedSearchId, savedSearchData);
      dispatch(Actions.savedSearch.update(savedSearch));
      return savedSearch;
    } catch (error) {
      throw new ServiceError('Failed to update saved search', error);
    }
  }

  async deleteSavedSearch(savedSearchId: number): Promise<void> {
    try {
      await this.apiClient.deleteSavedSearch(savedSearchId);
      dispatch(Actions.savedSearch.remove(savedSearchId));
    } catch (error) {
      throw new ServiceError('Failed to delete saved search', error);
    }
  }

  async loadAllSavedSearches(): Promise<void> {
    dispatch(Actions.savedSearch.loadingStart());
    try {
      const savedSearches = await this.apiClient.paginateAll(
        (params) => this.apiClient.getSavedSearches(params),
        { ordering: 'name' },
      );
      dispatch(Actions.savedSearch.setAll(savedSearches));
    } catch (error) {
      const serviceError = new ServiceError('Failed to load saved searches', error);
      dispatch(Actions.savedSearch.error(serviceError.message));
      throw serviceError;
    }
  }

  async connectSavedSearchToCanvas(savedSearchId: number, canvasId: number): Promise<void> {
    try {
      await this.apiClient.connectSavedSearchToCanvas(savedSearchId, canvasId);
      dispatch(Actions.savedSearch.connectToCanvas(savedSearchId, canvasId));
    } catch (error) {
      throw new ServiceError('Failed to connect saved search to canvas', error);
    }
  }

  async disconnectSavedSearchFromCanvas(savedSearchId: number, canvasId: number): Promise<void> {
    try {
      await this.apiClient.disconnectSavedSearchFromCanvas(savedSearchId, canvasId);
      dispatch(Actions.savedSearch.disconnectFromCanvas(savedSearchId, canvasId));
    } catch (error) {
      throw new ServiceError('Failed to disconnect saved search from canvas', error);
    }
  }
}
