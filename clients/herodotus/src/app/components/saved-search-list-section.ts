/**
 * SavedSearch List Section Component (Updated with checkbox interface)
 * Shows ALL saved searches with checkboxes for connecting to active canvas
 * Connected searches appear at top, unconnected below in alphabetical order
 */

import { BaseComponent } from './base/index.js';
import type { BaseComponentConfig } from './base/index.js';
import { div, h4, input, button, textarea } from './base/index.js';
import { COMPONENT_CLASSES, cn } from './base/index.js';
import type { SavedSearch } from '@app/types';
import type { ISavedSearchService, ISearchService } from '@app/services/interfaces.js';
import type { AppState } from '@app/state/index.js';
import { dispatch, Actions } from '@app/state/index.js';
import { confirmDelete, field, openFormModal, requiredText, withToasts } from './ui/index.js';

export interface SavedSearchListSectionConfig extends BaseComponentConfig {
  savedSearchService: ISavedSearchService;
  searchService: ISearchService;
}

interface SavedSearchWithConnectionState extends SavedSearch {
  isConnectedToActiveCanvas: boolean;
}

export class SavedSearchListSection extends BaseComponent<SavedSearchListSectionConfig> {
  private savedSearchService: ISavedSearchService;
  private selectedCanvasId: number | null = null;
  private allSavedSearches: SavedSearch[] = [];
  private noSearchesElement!: HTMLElement;
  private searchListContainer!: HTMLElement;
  private loadingElement!: HTMLElement;
  private errorElement!: HTMLElement;

  constructor(config: SavedSearchListSectionConfig) {
    super({
      className: cn('saved-search-list-section', config.className),
      ...config
    });

    this.savedSearchService = config.savedSearchService;
    this.setupComponent();
  }

  protected setupComponent(): void {
    const header = this.createHeader();
    this.loadingElement = this.createLoadingElement();
    this.errorElement = this.createErrorElement();
    this.noSearchesElement = this.createNoSearchesElement();
    this.searchListContainer = this.createSearchListContainer();

    // Append elements to container
    this.container.appendChild(header);
    this.container.appendChild(this.loadingElement);
    this.container.appendChild(this.errorElement);
    this.container.appendChild(this.noSearchesElement);
    this.container.appendChild(this.searchListContainer);

    this.setupStateSubscriptions();
    this.loadAllSavedSearches();
  }

  private createHeader(): HTMLElement {
    const savedSearchHeader = h4({
      textContent: 'Saved Searches',
      style: {
        fontSize: '14px',
        fontWeight: '600',
        marginRight: '10px',
      }
    });

    const createButton = this.createNewSearchButton();

    const wrapper = div({
      style: {
        display: 'flex',
        alignItems: 'center',
      }
    })

    wrapper.appendChild(savedSearchHeader);
    wrapper.appendChild(createButton);
    return wrapper;
  }

  private createNewSearchButton(): HTMLButtonElement {
    return button({
      className: cn('create-saved-search-btn'),
      textContent: '+',
      onClick: () => this.showCreateSavedSearchModal()
    });
  }

  private createLoadingElement(): HTMLElement {
    return div({
      className: cn('saved-search-loading', COMPONENT_CLASSES.isHidden),
      textContent: 'Loading saved searches...',
      style: {
        textAlign: 'center',
        padding: '20px 12px',
        color: 'var(--text-color)',
        fontSize: '13px',
        opacity: '0.7',
        fontStyle: 'italic'
      }
    });
  }

  private createErrorElement(): HTMLElement {
    return div({
      className: cn('saved-search-error', COMPONENT_CLASSES.isHidden),
      style: {
        padding: '12px',
        color: 'var(--error-color)',
        backgroundColor: 'var(--error-background)',
        border: '1px solid var(--error-border)',
        borderRadius: '4px',
        fontSize: '13px',
        marginBottom: '12px'
      }
    });
  }

  private createNoSearchesElement(): HTMLElement {
    return div({
      className: cn('saved-search-no-searches', COMPONENT_CLASSES.isHidden),
      children: [
        div({
          textContent: 'No saved searches found. Create your first search!',
          style: {
            textAlign: 'center',
            padding: '20px 12px',
            color: 'var(--text-color)',
            fontSize: '13px',
            opacity: '0.7',
            fontStyle: 'italic'
          }
        })
      ]
    });
  }

  private createSearchListContainer(): HTMLElement {
    return div({
      className: 'saved-search-list-container',
      style: {
        maxHeight: '400px',
        overflowY: 'auto'
      }
    });
  }

  private setupStateSubscriptions(): void {
    // Subscribe to selected canvas changes
    this.subscribeToState(
      (state: AppState) => state.canvas.selectedId,
      (selectedCanvasId: number | null) => {
        this.selectedCanvasId = selectedCanvasId;
        this.renderSearchList();
      }
    );

    // Subscribe to all saved searches
    this.subscribeToState(
      (state: AppState) => state.savedSearch.items,
      (allItems: SavedSearch[]) => {
        this.allSavedSearches = allItems;
        this.renderSearchList();
      }
    );

    // Subscribe to loading state
    this.subscribeToState(
      (state: AppState) => state.savedSearch.loading,
      (loading: boolean) => {
        this.updateLoadingState(loading);
      }
    );

    // Subscribe to error state
    this.subscribeToState(
      (state: AppState) => state.savedSearch.error,
      (error: string | null) => {
        this.updateErrorState(error);
      }
    );
  }

  private loadAllSavedSearches(): void {
    withToasts(() => this.savedSearchService.loadAllSavedSearches()).catch(() => {});
  }

  private renderSearchList(): void {
    // Clear existing content
    this.searchListContainer.innerHTML = '';

    if (this.allSavedSearches.length === 0) {
      this.noSearchesElement.classList.remove(COMPONENT_CLASSES.isHidden);
      return;
    }

    this.noSearchesElement.classList.add(COMPONENT_CLASSES.isHidden);

    // Sort searches: connected to active canvas first (by order), then unconnected (alphabetically)
    const sortedSearches = this.getSortedSearchesWithConnectionState();

    // Create sections
    const connectedSection = this.createConnectedSection(
      sortedSearches.filter(s => s.isConnectedToActiveCanvas)
    );
    const unconnectedSection = this.createUnconnectedSection(
      sortedSearches.filter(s => !s.isConnectedToActiveCanvas)
    );

    if (connectedSection) {
      this.searchListContainer.appendChild(connectedSection);
    }

    if (unconnectedSection) {
      this.searchListContainer.appendChild(unconnectedSection);
    }
  }

  private getSortedSearchesWithConnectionState(): SavedSearchWithConnectionState[] {
    return this.allSavedSearches
      .map(search => ({
        ...search,
        isConnectedToActiveCanvas: this.selectedCanvasId !== null &&
          search.canvases.includes(this.selectedCanvasId)
      }))
      .sort((a, b) => {
        // If both connected or both unconnected, sort alphabetically by name
        if (a.isConnectedToActiveCanvas === b.isConnectedToActiveCanvas) {
          return a.name.localeCompare(b.name);
        }
        // Connected searches come first
        return a.isConnectedToActiveCanvas ? -1 : 1;
      });
  }

  private createConnectedSection(connectedSearches: SavedSearchWithConnectionState[]): HTMLElement | null {
    if (connectedSearches.length === 0) return null;

    const section = div({
      className: 'connected-searches-section',
    });

    connectedSearches.forEach(search => {
      const item = this.createSearchItem(search, true);
      section.appendChild(item);
    });

    return section;
  }

  private createUnconnectedSection(unconnectedSearches: SavedSearchWithConnectionState[]): HTMLElement | null {
    if (unconnectedSearches.length === 0) return null;

    const section = div({
      className: 'unconnected-searches-section'
    });

    unconnectedSearches.forEach(search => {
      const item = this.createSearchItem(search, false);
      section.appendChild(item);
    });

    return section;
  }

  private createSearchItem(search: SavedSearchWithConnectionState, isChecked: boolean): HTMLElement {
    const item = div({
      className: cn(
        'saved-search-item',
        isChecked ? 'connected' : 'unconnected'
      ),
    });

    // Checkbox
    const checkboxContainer = div({
      className: 'checkbox-container',
      style: {
        marginRight: '12px',
        display: 'flex',
        alignItems: 'center'
      }
    });

    const checkbox = input({
      type: 'checkbox',
      checked: isChecked,
      disabled: this.selectedCanvasId === null,
      className: 'search-checkbox',
      onChange: (e) => this.handleCheckboxChange(search.id, (e.target as HTMLInputElement).checked)
    });

    checkboxContainer.appendChild(checkbox);

    // Search name and info
    const contentContainer = div({
      className: 'content-container',
      style: {
        flex: '1',
        display: 'flex',
        flexDirection: 'column',
        minWidth: '0'
      }
    });

    const nameElement = div({
      className: 'search-name',
      textContent: search.name,
      style: {
        fontWeight: '500',
        fontSize: '13px',
        color: 'var(--text-color)',
        marginBottom: '2px',
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        whiteSpace: 'nowrap'
      }
    });

    const queryPreview = div({
      className: 'search-query-preview',
      textContent: search.query ? `${search.query.substring(0, 50)}${search.query.length > 50 ? '...' : ''}` : `--`,
      style: {
        fontSize: '11px',
        color: 'var(--text-color)',
        opacity: '0.7',
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        whiteSpace: 'nowrap'
      }
    });

    contentContainer.appendChild(nameElement);
    contentContainer.appendChild(queryPreview);

    // Action buttons
    const actionsContainer = div({
      className: 'actions-container',
      style: {
        display: 'flex',
        alignItems: 'center',
        gap: '4px',
        marginLeft: '8px'
      }
    });

    const editButton = button({
      className: cn(COMPONENT_CLASSES.btn, 'edit-btn'),
      textContent: 'Edit',
      style: {
        fontSize: '11px',
        padding: '4px 8px'
      },
      onClick: (e) => {
        e.stopPropagation();
        this.showEditSavedSearchModal(search);
      }
    });

    const deleteButton = button({
      className: cn(COMPONENT_CLASSES.btn, 'delete-btn'),
      textContent: 'Delete',
      style: {
        fontSize: '11px',
        padding: '4px 8px'
      },
      onClick: (e) => {
        e.stopPropagation();
        this.deleteSavedSearch(search.id);
      }
    });

    actionsContainer.appendChild(editButton);
    actionsContainer.appendChild(deleteButton);

    // Assemble item
    item.appendChild(checkboxContainer);
    item.appendChild(contentContainer);
    item.appendChild(actionsContainer);

    return item;
  }

  private async handleCheckboxChange(savedSearchId: number, isChecked: boolean): Promise<void> {
    const canvasId = this.selectedCanvasId;
    if (canvasId === null) {
      return;
    }

    try {
      await withToasts(() => isChecked
        ? this.savedSearchService.connectSavedSearchToCanvas(savedSearchId, canvasId)
        : this.savedSearchService.disconnectSavedSearchFromCanvas(savedSearchId, canvasId));
    } catch {
      // The store did not change, so redraw to put the checkbox back
      this.renderSearchList();
    }
  }

  private updateLoadingState(loading: boolean): void {
    if (loading) {
      this.loadingElement.classList.remove(COMPONENT_CLASSES.isHidden);
      this.searchListContainer.classList.add(COMPONENT_CLASSES.isHidden);
      this.errorElement.classList.add(COMPONENT_CLASSES.isHidden);
    } else {
      this.loadingElement.classList.add(COMPONENT_CLASSES.isHidden);
      this.searchListContainer.classList.remove(COMPONENT_CLASSES.isHidden);
    }
  }

  private updateErrorState(error: string | null): void {
    if (error) {
      this.errorElement.textContent = error;
      this.errorElement.classList.remove(COMPONENT_CLASSES.isHidden);
      this.searchListContainer.classList.add(COMPONENT_CLASSES.isHidden);
    } else {
      this.errorElement.classList.add(COMPONENT_CLASSES.isHidden);
      if (!this.loadingElement.classList.contains(COMPONENT_CLASSES.isHidden) === false) {
        this.searchListContainer.classList.remove(COMPONENT_CLASSES.isHidden);
      }
    }
  }

  private showCreateSavedSearchModal(): void {
    const canvasId = this.selectedCanvasId;
    if (canvasId === null) {
      dispatch(Actions.showErrorToast('Please select a canvas first'));
      return;
    }
    this.openSavedSearchForm('Create Saved Search', 'Create Search', { name: '', query: '' }, async values => {
      await withToasts(() => this.savedSearchService.createSavedSearch({ ...values, canvases: [canvasId] }), {
        pending: 'Creating saved search...',
        success: 'Saved search created successfully!'
      });
    });
  }

  private showEditSavedSearchModal({ id, name, query, canvases }: SavedSearch): void {
    this.openSavedSearchForm('Edit Saved Search', 'Save Changes', { name, query }, async values => {
      await withToasts(() => this.savedSearchService.updateSavedSearch(id, { id, ...values, canvases }), {
        pending: 'Updating saved search...',
        success: 'Saved search updated successfully!'
      });
    });
  }

  private openSavedSearchForm(
    title: string,
    submitText: string,
    initial: Pick<SavedSearch, 'name' | 'query'>,
    save: (values: Pick<SavedSearch, 'name' | 'query'>) => Promise<void>
  ): void {
    openFormModal({
      title,
      submitText,
      fields: [
        field('Name:', input({ type: 'text', name: 'name', required: true, value: initial.name, disable_1_pass: true })),
        field('Query:', textarea({
          name: 'query',
          rows: 6,
          value: initial.query,
          placeholder: 'Write your query here...',
          className: 'modal-code'
        }))
      ],
      onSubmit: data => save({
        name: requiredText(data, 'name', 'Saved search name is required'),
        query: String(data.get('query') ?? '').trim()
      })
    });
  }

  private async deleteSavedSearch(savedSearchId: number): Promise<void> {
    const confirmed = await confirmDelete(
      'Delete Saved Search',
      'Are you sure you want to delete this saved search? This action cannot be undone.'
    );
    if (!confirmed) return;

    await withToasts(() => this.savedSearchService.deleteSavedSearch(savedSearchId), {
      pending: 'Deleting saved search...',
      success: 'Saved search deleted successfully!'
    }).catch(() => {});
  }
}
