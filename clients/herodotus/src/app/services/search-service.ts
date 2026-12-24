/**
 * Search Service - runs event searches and keeps the store in step
 */

import type { ApiClient } from '@app/utils/api-client.js';
import type { ISearchService } from './interfaces.js';
import { ServiceError } from './service-error.js';
import { dispatch, Actions } from '@app/state/index.js';

export class SearchService implements ISearchService {
  // Identifies the newest search, so that older replies can be ignored
  private latestSearch = 0;

  constructor(private apiClient: ApiClient) {}

  async searchEvents(query: string): Promise<void> {
    if (!query.trim()) {
      this.clearSearch();
      return;
    }

    const search = ++this.latestSearch;
    dispatch(Actions.search.loadingStart());

    try {
      const results = await this.apiClient.searchEvents({ query });
      if (search !== this.latestSearch) return;

      dispatch(Actions.search.setResults(results));
    } catch (error) {
      if (search !== this.latestSearch) return;

      dispatch(Actions.search.loadingEnd());
      throw new ServiceError('Search failed', error);
    }
  }

  clearSearch(): void {
    this.latestSearch++;
    dispatch(Actions.search.clear());
  }
}
