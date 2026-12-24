/**
 * CollapsibleSidebar Component (Updated with standardized patterns)
 * Provides a collapsible sidebar that floats on top of the timeline interface
 */

import { BaseComponent } from './base/index.js';
import type { BaseComponentConfig } from './base/index.js';
import { div, button } from './base/index.js';
import { COMPONENT_CLASSES, cn, toggleClass } from './base/index.js';
import { dispatch, Actions } from '@app/state/index.js';
import type { AppState } from '@app/state/index.js';
import { CanvasListSection } from './canvas-list-section.js';
import { SavedSearchListSection } from './saved-search-list-section.js';
import type { ICanvasService, ISavedSearchService, ISearchService } from '@app/services/interfaces.js';

export interface CollapsibleSidebarConfig extends BaseComponentConfig {
  canvasService: ICanvasService;
  savedSearchService: ISavedSearchService;
  searchService: ISearchService;
  isVisible: boolean;
}

export class CollapsibleSidebar extends BaseComponent<CollapsibleSidebarConfig> {
  private sidebarPanel!: HTMLElement;
  private toggleButton!: HTMLElement;
  private sidebarContent!: HTMLElement;
  private resizeHandle!: HTMLElement;
  private isVisible = false;

  // Resize functionality properties
  private isResizing = false;
  private currentWidth = 320; // Default width
  private minWidth = 280;
  private maxWidth = 600;
  private startX = 0;
  private startWidth = 0;

  private canvasListSection: CanvasListSection | undefined;
  private savedSearchListSection: SavedSearchListSection | undefined;

  constructor(config: CollapsibleSidebarConfig) {
    super({
      className: cn('collapsible-sidebar-container', config.className),
      ...config
    });

    this.setupComponent();
  }

  protected setupComponent(): void {
    this.toggleButton = this.createToggleButton();
    this.sidebarPanel = this.createSidebarPanel();
    this.resizeHandle = this.createResizeHandle();

    // Toggle button goes outside the sidebar panel so it's always accessible
    this.container.appendChild(this.toggleButton);
    this.container.appendChild(this.sidebarPanel);
    // Resize handle goes inside the sidebar panel
    this.sidebarPanel.appendChild(this.resizeHandle);

    this.setupSections();
    this.setupEventListeners();
    this.setupResizeListeners();
    this.setupStateSubscriptions();
    this.show();
  }

  private createToggleButton(): HTMLElement {
    return button({
      className: cn(
        'sidebar-toggle-button',
        COMPONENT_CLASSES.btn,
        COMPONENT_CLASSES.clickable
      ),
      innerHTML: this.getToggleIcon(false),
      title: 'Toggle Sidebar',
      attributes: {
        'aria-label': 'Toggle Sidebar'
      }
    });
  }

  private createSidebarPanel(): HTMLElement {
    const panel = div({
      className: 'sidebar-panel',
      style: {
        width: `${this.currentWidth}px`
      }
    });

    // Add sidebar header
    const header = div({
      className: cn('sidebar-header', COMPONENT_CLASSES.flex, COMPONENT_CLASSES.flexBetween),
      children: [
        button({
          className: cn('sidebar-close-button', COMPONENT_CLASSES.clickable),
          innerHTML: '&times;',
          attributes: { 'aria-label': 'Close Sidebar' },
          onClick: (e) => {
            e.stopPropagation();
            this.hide();
          }
        })
      ]
    });

    this.sidebarContent = div({
      className: cn('sidebar-content', COMPONENT_CLASSES.componentContent)
    });

    panel.appendChild(header);
    panel.appendChild(this.sidebarContent);

    return panel;
  }

  private createResizeHandle(): HTMLElement {
    return div({
      className: 'sidebar-resize-handle',
      style: {
        position: 'absolute',
        left: '0',
        top: '0',
        width: '4px',
        height: '100%',
        cursor: 'col-resize',
        backgroundColor: 'transparent',
        zIndex: '10'
      },
      attributes: {
        'aria-label': 'Resize Sidebar'
      }
    });
  }

  private setupSections(): void {
    if (!this.sidebarContent) return;

    // Initialize Canvas list section
    this.canvasListSection = new CanvasListSection({
      canvasService: this.config.canvasService,
      parentContainer: this.sidebarContent,
    });


    // Initialize SavedSearch list section
    this.savedSearchListSection = new SavedSearchListSection({
      savedSearchService: this.config.savedSearchService,
      searchService: this.config.searchService,
      parentContainer: this.sidebarContent,
    });
  }

  private getToggleIcon(isVisible: boolean): string {
    return isVisible ? '&times;' : '&#9776;'; // Close icon : Hamburger menu icon
  }

  private setupEventListeners(): void {
    // Toggle button click
    this.addEventListener(this.toggleButton, 'click', (e) => {
      e.stopPropagation();
      this.toggle();
    });
  }

  private setupResizeListeners(): void {
    // Resize handle mouse events
    this.addEventListener(this.resizeHandle, 'mousedown', this.handleResizeStart.bind(this));

    // Dragging can leave the handle, so follow it on the document
    this.addEventListener(document, 'mousemove', this.handleResizeMove.bind(this));
    this.addEventListener(document, 'mouseup', this.handleResizeEnd.bind(this));
  }

  private handleResizeStart(e: MouseEvent): void {
    e.preventDefault();
    e.stopPropagation();

    this.isResizing = true;
    this.startX = e.clientX;
    this.startWidth = this.currentWidth;

    // Add visual feedback during resize
    this.resizeHandle.style.backgroundColor = 'rgba(74, 144, 226, 0.5)';
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  }

  private handleResizeMove(e: MouseEvent): void {
    if (!this.isResizing) return;

    e.preventDefault();

    // Calculate new width (drag left increases width since sidebar is on the right)
    const deltaX = this.startX - e.clientX;
    const newWidth = Math.max(this.minWidth, Math.min(this.maxWidth, this.startWidth + deltaX));

    this.currentWidth = newWidth;
    this.updateSidebarWidth();
  }

  private handleResizeEnd(e: MouseEvent): void {
    if (!this.isResizing) return;

    e.preventDefault();

    this.isResizing = false;

    // Remove visual feedback
    this.resizeHandle.style.backgroundColor = 'transparent';
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
  }

  private updateSidebarWidth(): void {
    if (!this.sidebarPanel) return;

    this.sidebarPanel.style.width = `${this.currentWidth}px`;
    this.updateSidebarPosition();
  }

  private updateSidebarPosition(): void {
    if (!this.sidebarPanel) return;

    // Update the right position based on current width and visibility
    if (this.isVisible) {
      this.sidebarPanel.style.right = '0px';
    } else {
      this.sidebarPanel.style.right = `-${this.currentWidth}px`;
    }
  }

  private setupStateSubscriptions(): void {
    // Subscribe to sidebar visibility changes from state
    this.subscribeToState(
      (state: AppState) => state.ui.sidebarVisible,
      (visible: boolean) => {
        if (visible !== this.isVisible) {
          this.updateVisibility(visible);
        }
      }
    );
  }

  private updateVisibility(visible: boolean): void {
    this.isVisible = visible;

    // Guard against calling this before component is set up
    if (!this.sidebarPanel || !this.toggleButton) {
      return;
    }

    // Update container classes
    toggleClass(this.container, 'sidebar-visible', visible);
    toggleClass(this.sidebarPanel, 'sidebar-panel-open', visible);

    // Update sidebar panel position based on current width
    this.updateSidebarPosition();

    // Update toggle button
    this.toggleButton.innerHTML = this.getToggleIcon(visible);
    this.toggleButton.title = visible ? 'Close Sidebar' : 'Open Sidebar';
  }

  public override toggle(): void {
    if (this.isVisible) {
      this.hide();
    } else {
      this.show();
    }
  }

  public override show(): void {
    dispatch(Actions.ui.sidebarShow());
  }

  public override hide(): void {
    dispatch(Actions.ui.sidebarHide());
  }

  public isOpen(): boolean {
    return this.isVisible;
  }

  protected override onDestroy(): void {
    // Clean up Canvas list section
    if (this.canvasListSection) {
      this.canvasListSection.destroy();
    }

    // Clean up SavedSearch list section
    if (this.savedSearchListSection) {
      this.savedSearchListSection.destroy();
    }
  }

  protected override onUpdate(oldConfig: Required<CollapsibleSidebarConfig>, newConfig: Required<CollapsibleSidebarConfig>): void {
    // Update visibility if changed
    if (oldConfig.isVisible !== newConfig.isVisible) {
      this.updateVisibility(newConfig.isVisible);
    }

    // If services changed, we would need to recreate sections
    // This is complex, so for now we'll assume services don't change
  }
}
