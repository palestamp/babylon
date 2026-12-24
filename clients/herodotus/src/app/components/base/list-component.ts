/**
 * Base List Component
 * Standardized list component with common patterns for item management
 */

import { BaseComponent } from './base-component.js';
import type { BaseComponentConfig } from './base-component.js';
import { div, button } from './dom-builder.js';
import { COMPONENT_CLASSES, cn, toggleClass } from './css-utilities.js';

export interface ListItem {
  id: number | string;
  [key: string]: any;
}

export interface ListComponentConfig<T extends ListItem> extends BaseComponentConfig {
  createButtonText?: string;
  onCreateClick?: () => void;
  onItemClick?: (item: T) => void;
  onItemEdit?: (item: T) => void;
  onItemDelete?: (item: T) => void;
  emptyStateMessage?: string;
  loadingMessage?: string;
}

export abstract class ListComponent<T extends ListItem> extends BaseComponent<ListComponentConfig<T>> {
  protected createButton!: HTMLElement;
  protected listContainer!: HTMLElement;
  protected loadingElement!: HTMLElement;
  protected errorElement!: HTMLElement;

  protected items: T[] = [];
  protected selectedId: number | string | null = null;
  protected loading = false;
  protected error: string | null = null;

  constructor(config: ListComponentConfig<T>) {
    super({
      emptyStateMessage: 'No items found',
      loadingMessage: 'Loading...',
      ...config
    });
  }

  protected setupComponent(): void {
    this.listContainer = this.createListContainer();
    this.loadingElement = this.createLoadingElement();
    this.errorElement = this.createErrorElement();

    this.container.appendChild(this.listContainer);
    if (this.config.createButtonText) {
      this.createButton = this.createActionButton();
      this.container.appendChild(this.createButton);
    }
    this.container.appendChild(this.loadingElement);
    this.container.appendChild(this.errorElement);
  }

  private createActionButton(): HTMLElement {
    return button({
      className: cn(
        COMPONENT_CLASSES.btn,
        COMPONENT_CLASSES.btnPrimary,
        'list-create-button'
      ),
      textContent: this.config.createButtonText,
      onClick: () => this.config.onCreateClick?.()
    });
  }

  private createListContainer(): HTMLElement {
    return div({
      className: cn(COMPONENT_CLASSES.list, 'list-container')
    });
  }

  private createLoadingElement(): HTMLElement {
    return div({
      className: cn('list-loading', COMPONENT_CLASSES.isHidden),
      textContent: this.config.loadingMessage
    });
  }

  private createErrorElement(): HTMLElement {
    const errorEl = div({
      className: cn('list-error', COMPONENT_CLASSES.isHidden),
      children: [
        div({ className: 'error-message' }),
        button({
          className: cn(COMPONENT_CLASSES.btn, COMPONENT_CLASSES.btnSecondary, 'retry-button'),
          textContent: 'Retry',
          onClick: () => this.retryLoad()
        })
      ]
    });

    return errorEl;
  }

  /**
   * Abstract method to create individual list items
   * Must be implemented by subclasses
   */
  protected abstract createListItem(item: T): HTMLElement;

  /**
   * Abstract method to handle retry logic
   * Must be implemented by subclasses
   */
  protected abstract retryLoad(): void;

  /**
   * Set the list items and re-render
   */
  public setItems(items: T[]): void {
    this.items = items;
    this.renderList();
    this.updateVisibilityStates();
  }

  /**
   * Add an item to the list
   */
  public addItem(item: T): void {
    this.items.push(item);
    this.renderList();
    this.updateVisibilityStates();
  }

  /**
   * Update an existing item in the list
   */
  public updateItem(updatedItem: T): void {
    const index = this.items.findIndex(item => item.id === updatedItem.id);
    if (index !== -1) {
      this.items[index] = updatedItem;
      this.renderList();
    }
  }

  /**
   * Remove an item from the list
   */
  public removeItem(itemId: number | string): void {
    this.items = this.items.filter(item => item.id !== itemId);
    if (this.selectedId === itemId) {
      this.selectedId = null;
    }
    this.renderList();
    this.updateVisibilityStates();
  }

  /**
   * Set the selected item
   */
  public setSelectedId(itemId: number | string | null): void {
    this.selectedId = itemId;
    this.updateSelection();
  }

  /**
   * Set loading state
   */
  public setLoading(loading: boolean): void {
    this.loading = loading;
    this.updateVisibilityStates();
  }

  /**
   * Set error state
   */
  public setError(error: string | null): void {
    this.error = error;
    if (error && this.errorElement) {
      const errorMessage = this.errorElement.querySelector('.error-message');
      if (errorMessage) {
        errorMessage.textContent = error;
      }
    }
    this.updateVisibilityStates();
  }

  /**
   * Render the entire list
   */
  private renderList(): void {
    // Guard against calling this before component is set up
    if (!this.listContainer) {
      return;
    }

    this.listContainer.innerHTML = '';

    this.items.forEach(item => {
      const itemElement = this.createListItem(item);
      this.listContainer.appendChild(itemElement);
    });

    this.updateSelection();
  }

  /**
   * Update selection highlighting
   */
  private updateSelection(): void {
    // Guard against calling this before component is set up
    if (!this.listContainer) {
      return;
    }

    const items = this.listContainer.querySelectorAll('[data-item-id]');
    items.forEach(item => {
      const itemId = item.getAttribute('data-item-id');
      toggleClass(item as HTMLElement, COMPONENT_CLASSES.isSelected, itemId === String(this.selectedId));
    });
  }

  /**
   * Update visibility of different states (loading, error, empty, content)
   */
  private updateVisibilityStates(): void {
    const hasItems = this.items.length > 0;
    const showLoading = this.loading;
    const showError = !this.loading && !!this.error;
    const showContent = !this.loading && !this.error && hasItems;

    // Toggle loading state
    toggleClass(this.loadingElement, COMPONENT_CLASSES.isVisible, showLoading);
    toggleClass(this.loadingElement, COMPONENT_CLASSES.isHidden, !showLoading);

    // Toggle error state
    toggleClass(this.errorElement, COMPONENT_CLASSES.isVisible, showError);
    toggleClass(this.errorElement, COMPONENT_CLASSES.isHidden, !showError);

    // Toggle list content
    toggleClass(this.listContainer, COMPONENT_CLASSES.isVisible, showContent);
    toggleClass(this.listContainer, COMPONENT_CLASSES.isHidden, !showContent);

    // Toggle create button based on loading/error state
    if (this.createButton) {
      toggleClass(this.createButton, COMPONENT_CLASSES.isHidden, showLoading || showError);
    }
  }

  /**
   * Helper method to create standard list item with actions
   */
  protected createStandardListItem(
    item: T,
    nameSelector: (item: T) => string,
    additionalContent?: HTMLElement[]
  ): HTMLElement {
    const itemElement = div({
      className: cn(COMPONENT_CLASSES.listItem, 'list-item'),
      dataset: { itemId: String(item.id) }
    });

    // Item content
    const contentElement = div({
      className: cn(COMPONENT_CLASSES.listItemContent, COMPONENT_CLASSES.clickable),
      textContent: nameSelector(item)
    });

    this.addEventListener(contentElement, 'click', () => {
      this.config.onItemClick?.(item);
    });

    // Item actions
    const actionsElement = div({
      className: cn(COMPONENT_CLASSES.listItemActions, 'list-item-actions')
    });

    if (this.config.onItemEdit) {
      const editButton = button({
        className: cn(COMPONENT_CLASSES.clickable, 'list-item-action-button', 'edit'),
        innerHTML: '✏️',
        title: 'Edit',
        onClick: (e) => {
          e.stopPropagation();
          this.config.onItemEdit?.(item);
        }
      });
      actionsElement.appendChild(editButton);
    }

    if (this.config.onItemDelete) {
      const deleteButton = button({
        className: cn(COMPONENT_CLASSES.clickable, 'list-item-action-button', 'delete'),
        innerHTML: '🗑️',
        title: 'Delete',
        onClick: (e) => {
          e.stopPropagation();
          this.config.onItemDelete?.(item);
        }
      });
      actionsElement.appendChild(deleteButton);
    }

    // Assemble the item
    itemElement.appendChild(contentElement);

    if (additionalContent) {
      additionalContent.forEach(content => itemElement.appendChild(content));
    }

    itemElement.appendChild(actionsElement);

    return itemElement;
  }
}
