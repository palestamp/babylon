/**
 * Canvas Service - loads and changes canvases, and keeps the store in step
 */

import type { Canvas, CanvasCreateRequest, CanvasUpdateRequest } from '@app/types';
import type { ICanvasService } from './interfaces.js';
import type { ApiClient } from '@app/utils/api-client.js';
import { ServiceError } from './service-error.js';
import { dispatch, Actions } from '@app/state/index.js';

export class CanvasService implements ICanvasService {
  constructor(private apiClient: ApiClient) { }

  async createCanvas(canvasData: CanvasCreateRequest): Promise<Canvas> {
    try {
      const canvas = await this.apiClient.createCanvas(canvasData);
      dispatch(Actions.canvas.add(canvas));
      return canvas;
    } catch (error) {
      throw new ServiceError('Failed to create canvas', error);
    }
  }

  async updateCanvas(canvasId: number, canvasData: CanvasUpdateRequest): Promise<Canvas> {
    try {
      const canvas = await this.apiClient.updateCanvas(canvasId, canvasData);
      dispatch(Actions.canvas.update(canvas));
      return canvas;
    } catch (error) {
      throw new ServiceError('Failed to update canvas', error);
    }
  }

  async deleteCanvas(canvasId: number): Promise<void> {
    try {
      await this.apiClient.deleteCanvas(canvasId);
      dispatch(Actions.canvas.remove(canvasId));
    } catch (error) {
      throw new ServiceError('Failed to delete canvas', error);
    }
  }

  async loadCanvases(): Promise<void> {
    dispatch(Actions.canvas.loadingStart());
    try {
      const canvases = await this.apiClient.paginateAll(
        (params) => this.apiClient.getCanvases(params),
        { ordering: '-created_at' },
      );
      dispatch(Actions.canvas.set(canvases));
    } catch (error) {
      const serviceError = new ServiceError('Failed to load canvases', error);
      dispatch(Actions.canvas.error(serviceError.message));
      throw serviceError;
    }
  }
}
