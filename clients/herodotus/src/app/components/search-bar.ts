/**
 * SearchBar Component (Updated with standardized patterns)
 * Provides a search input with debounced queries for filtering timeline events
 */

import { BaseComponent } from './base/index.js';
import type { BaseComponentConfig } from './base/index.js';
import { input } from './base/index.js';
import { cn } from './base/index.js';
import { dispatch, Actions } from '@app/state/index.js';
import { withToasts } from './ui/with-toasts.js';
import type { AppState } from '@app/state/types.js';
import type { ISavedSearchService } from '@app/services/interfaces.js';
import type { SavedSearchCreateRequest } from '@app/types/index.js';

export interface SearchBarConfig extends BaseComponentConfig {
  onSearch?: (query: string) => void;
  onClear?: () => void;
  placeholder?: string;
  debounceMs?: number;
  savedSearchService?: ISavedSearchService;
}

export class SearchBar extends BaseComponent<SearchBarConfig> {
  private searchTimeout: number | undefined;
  private searchInput!: HTMLInputElement;
  private savedSearchService: ISavedSearchService | undefined;
  private activeCanvasId: number | null = null;

  constructor(config: SearchBarConfig) {
    super({
      className: cn('search-bar-container', config.className),
      ...config
    });

    this.savedSearchService = config.savedSearchService;

    // Call setupComponent AFTER constructor is complete to ensure proper 'this' context
    this.setupComponent();
  }

  private setupComponent(): void {
    this.searchInput = this.createSearchInput();
    this.container.appendChild(this.searchInput);

    this.setupEventListeners();
    this.setupStateSubscriptions();
  }

  private createSearchInput(): HTMLInputElement {
    return input({
      className: cn(
        'search-bar-input',
      ),
      type: 'text',
      placeholder: this.config.placeholder || 'Search events...',
      attributes: {
        'autocomplete': 'off',
        'aria-label': 'Search timeline events'
      }
    });
  }

  private setupEventListeners(): void {
    // Input event for debounced search
    this.addEventListener(this.searchInput, 'input', (e) => {
      const query = (e.target as HTMLInputElement).value.trim();
      this.debouncedSearch(query);
    });

    // Keydown event for Enter key to create saved search
    this.addEventListener(this.searchInput, 'keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const query = (e.target as HTMLInputElement).value.trim();
        this.createSavedSearchFromQuery(query);
      }
    });
  }

  private setupStateSubscriptions(): void {
    // Subscribe to active canvas changes
    this.subscribeToState(
      (state: AppState) => state.canvas.selectedId,
      (activeCanvasId: number | null) => {
        this.activeCanvasId = activeCanvasId;
      }
    );

    // Subscribe to search loading state
    this.subscribeToState(
      (state: AppState) => state.search?.loading,
      (loading: boolean | undefined) => {
        this.updateLoadingState(loading || false);
      }
    );
  }

  private debouncedSearch(query: string): void {
    // Clear existing timeout
    if (this.searchTimeout) {
      clearTimeout(this.searchTimeout);
    }

    // If query is empty, clear results
    if (!query) {
      this.clearSearch();
      return;
    }

    // Set new timeout for debounced search
    this.searchTimeout = window.setTimeout(() => {
      this.performSearch(query);
      this.searchTimeout = undefined;
    }, this.config.debounceMs || 300);
  }

  private performSearch(query: string): void {
    if (!query.trim()) {
      return;
    }

    // Call config callback
    this.config.onSearch?.(query);
  }

  private clearSearch(): void {
    this.searchInput.value = '';
    this.config.onClear?.();
  }

  private async createSavedSearchFromQuery(query: string): Promise<void> {
    if (!query) {
      dispatch(Actions.showErrorToast('Please enter a search query first'));
      return;
    }

    if (!this.savedSearchService) {
      dispatch(Actions.showErrorToast('Saved search service not available'));
      return;
    }

    if (!this.activeCanvasId) {
      dispatch(Actions.showErrorToast('Please select a canvas first to save searches'));
      return;
    }

    const savedSearchService = this.savedSearchService;
    const savedSearchData: SavedSearchCreateRequest = {
      name: `"${query}"`,
      canvases: [this.activeCanvasId],
      query
    };
    await withToasts(() => savedSearchService.createSavedSearch(savedSearchData), {
      pending: 'Creating saved search...',
      success: 'Saved search created successfully!'
    }).catch(() => {});
  }

  private updateLoadingState(loading: boolean): void {
    if (loading) {
      this.searchInput.classList.add('hrd-is-loading');
      this.searchInput.setAttribute('aria-busy', 'true');
    } else {
      this.searchInput.classList.remove('hrd-is-loading');
      this.searchInput.setAttribute('aria-busy', 'false');
    }
  }

  public focus(): void {
    this.searchInput.focus();
  }

  public getValue(): string {
    return this.searchInput.value;
  }


  protected override onDestroy(): void {
    // Clear any pending search timeout
    if (this.searchTimeout) {
      clearTimeout(this.searchTimeout);
      this.searchTimeout = undefined;
    }
  }

  protected override onUpdate(oldConfig: Required<SearchBarConfig>, newConfig: Required<SearchBarConfig>): void {
    // Update placeholder if changed
    if (oldConfig.placeholder !== newConfig.placeholder) {
      this.searchInput.placeholder = newConfig.placeholder || 'Search events...';
    }

    // Update debounce time if changed
    if (oldConfig.debounceMs !== newConfig.debounceMs) {
      // Clear existing timeout and restart with new delay if there's a pending search
      if (this.searchTimeout) {
        clearTimeout(this.searchTimeout);
        const query = this.searchInput.value.trim();
        if (query) {
          this.debouncedSearch(query);
        }
      }
    }
  }
}
