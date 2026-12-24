/**
 * Canvas List Section Component (Updated with standardized patterns)
 * Manages the display and interaction with Canvas items in the sidebar
 */

import { ListComponent } from './base/index.js';
import type { ListComponentConfig } from './base/index.js';
import { div, h4, input, button } from './base/index.js';
import { cn } from './base/index.js';
import type { Canvas } from '@app/types';
import type { ICanvasService } from '@app/services/interfaces.js';
import type { AppState } from '@app/state/index.js';
import { dispatch, Actions } from '@app/state/index.js';
import { confirmDelete, field, openFormModal, requiredText, withToasts } from './ui/index.js';

export interface CanvasListSectionConfig extends ListComponentConfig<Canvas> {
  canvasService: ICanvasService;
}

// Canvas already has id property, so we can use it directly as ListItem
type CanvasItem = Canvas;

export class CanvasListSection extends ListComponent<CanvasItem> {
  private canvasService: ICanvasService;

  constructor(config: CanvasListSectionConfig) {
    super({
      className: cn('canvas-list-section', config.className),
      emptyStateMessage: 'No canvases found',
      loadingMessage: 'Loading canvases...',
      onItemClick: (canvas) => this.selectCanvas(canvas.id),
      onItemEdit: (canvas) => this.openCanvasForm(canvas),
      onItemDelete: (canvas) => this.deleteCanvas(canvas.id),
      ...config
    });

    this.canvasService = config.canvasService;

    const header = this.createHeader()
    this.container.appendChild(header);
    this.setupComponent();
    this.loadCanvases();
  }

  protected override setupComponent(): void {
    super.setupComponent();
    this.setupStateSubscriptions();
  }

  private createHeader(): HTMLElement {
    const savedSearchHeader = h4({
      textContent: 'Canvases',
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
      onClick: () => this.openCanvasForm()
    });
  }

  protected override createListItem(canvas: CanvasItem): HTMLElement {
    return this.createStandardListItem(
      canvas,
      (canvas) => canvas.name
    );
  }

  protected override retryLoad(): void {
    this.loadCanvases();
  }

  private setupStateSubscriptions(): void {
    // Subscribe to canvas items
    this.subscribeToState(
      (state: AppState) => state.canvas.items,
      (canvases: Canvas[]) => {
        this.setItems(canvases);
      }
    );

    // Subscribe to canvas error state
    this.subscribeToState(
      (state: AppState) => state.canvas.error,
      (error: string | null) => {
        this.setError(error);
      }
    );

    // Subscribe to canvas loading state
    this.subscribeToState(
      (state: AppState) => state.canvas.loading,
      (loading: boolean) => {
        this.setLoading(loading);
      }
    );

    // Subscribe to selected canvas
    this.subscribeToState(
      (state: AppState) => state.canvas.selectedId,
      (selectedId: number | null) => {
        this.setSelectedId(selectedId);
      }
    );

  }

  private loadCanvases(): void {
    withToasts(() => this.canvasService.loadCanvases()).catch(() => {});
  }

  private selectCanvas(canvasId: number): void {
    dispatch(Actions.canvas.select(canvasId));
  }

  private openCanvasForm(canvas?: Canvas): void {
    openFormModal({
      title: canvas ? 'Edit Canvas' : 'New Canvas',
      submitText: canvas ? 'Save Changes' : 'New Canvas',
      fields: [
        field('Name:', input({ type: 'text', name: 'name', required: true, value: canvas?.name ?? '', disable_1_pass: true }))
      ],
      onSubmit: async data => {
        const name = requiredText(data, 'name', 'Canvas name is required');
        if (canvas) {
          await withToasts(() => this.canvasService.updateCanvas(canvas.id, { id: canvas.id, name }), {
            pending: 'Updating canvas...',
            success: 'Canvas updated successfully!'
          });
        } else {
          await withToasts(() => this.canvasService.createCanvas({ name }), {
            pending: 'Creating canvas...',
            success: 'Canvas created successfully!'
          });
        }
      }
    });
  }

  private async deleteCanvas(canvasId: number): Promise<void> {
    const confirmed = await confirmDelete(
      'Delete Canvas',
      'Are you sure you want to delete this canvas? This will also delete all associated saved searches. This action cannot be undone.'
    );
    if (!confirmed) return;

    try {
      await withToasts(() => this.canvasService.deleteCanvas(canvasId), {
        pending: 'Deleting canvas...',
        success: 'Canvas deleted successfully!'
      });
    } catch {
      return;
    }

    const newCanvasSelectedId = this.items[0]?.id;
    if (newCanvasSelectedId) {
      dispatch(Actions.canvas.select(newCanvasSelectedId));
    }
  }
}
