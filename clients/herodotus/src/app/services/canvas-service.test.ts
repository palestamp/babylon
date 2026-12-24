import { describe, expect, it, vi } from 'vitest';
import type { ApiClient } from '@app/utils/api-client.js';
import { getStateManager, initializeStateManager } from '@app/state/index.js';
import { CanvasService, ServiceError } from './index.js';

// Runs in Node: a service that touches the DOM fails here
describe('CanvasService', () => {
  it('writes successful changes to the store and leaves it alone on failure', async () => {
    initializeStateManager();
    const api = {
      createCanvas: vi.fn().mockResolvedValue({ id: 7, name: 'Rome' }),
      deleteCanvas: vi.fn().mockRejectedValueOnce(new Error('in use')).mockResolvedValue(undefined),
    };
    const service = new CanvasService(api as unknown as ApiClient);
    const names = () => getStateManager().getState().canvas.items.map(canvas => canvas.name);

    await service.createCanvas({ name: 'Rome' });
    expect(names()).toEqual(['Rome']);

    const failure = await service.deleteCanvas(7).catch(error => error);
    expect(failure).toBeInstanceOf(ServiceError);
    expect(failure.message).toBe('Failed to delete canvas: in use');
    expect(names()).toEqual(['Rome']);

    await service.deleteCanvas(7);
    expect(names()).toEqual([]);
    expect(getStateManager().getState().ui.latestToast).toBeNull();
  });
});
