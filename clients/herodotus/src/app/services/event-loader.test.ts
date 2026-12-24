import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Actions, dispatch, initializeStateManager } from '@app/state/index.js';
import type { IEventService } from './interfaces.js';
import { EventLoader } from './event-loader.js';

describe('EventLoader', () => {
  const load = vi.fn<IEventService['loadEventsInRange']>();
  const onError = vi.fn();
  const settle = () => vi.advanceTimersByTimeAsync(60);

  beforeEach(async () => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    load.mockResolvedValue(undefined);
    initializeStateManager();
    dispatch(Actions.canvas.select(1));
    dispatch(Actions.savedSearch.setAll([
      { id: 10, name: 'Wars', query: 'war', canvases: [1] },
      { id: 11, name: 'Births', query: 'born', canvases: [2] },
    ]));
    new EventLoader({ loadEventsInRange: load } as Partial<IEventService> as IEventService, onError).start();
    await settle();
    load.mockClear();
  });
  afterEach(() => vi.useRealTimers());

  it('loads once per change that affects the visible events, and only then', async () => {
    // Several relevant changes at once: one request, for the final state
    dispatch(Actions.viewport.pan(100));
    dispatch(Actions.viewport.pan(100));
    dispatch(Actions.savedSearch.connectToCanvas(11, 1));
    await settle();
    expect(load).toHaveBeenCalledTimes(1);

    dispatch(Actions.savedSearch.update({ id: 10, name: 'Wars', query: 'battle', canvases: [1] }));
    await settle();
    expect(load).toHaveBeenCalledTimes(2);

    // Nothing here changes which events are shown
    dispatch(Actions.savedSearch.update({ id: 10, name: 'Renamed', query: 'battle', canvases: [1] }));
    dispatch(Actions.savedSearch.add({ id: 12, name: 'Other', query: 'x', canvases: [2] }));
    dispatch(Actions.canvas.update({ id: 1, name: 'Renamed' }));
    dispatch(Actions.viewport.resize(500, 300));
    dispatch(Actions.showInfoToast('hello'));
    await settle();
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('cancels at once when the canvas changes, and reports only failures that still matter', async () => {
    let failFirst!: (error: Error) => void;
    load.mockReturnValueOnce(new Promise((_, reject) => { failFirst = reject; }));
    load.mockRejectedValueOnce(new Error('Server is down'));
    dispatch(Actions.viewport.pan(100));
    await settle();
    const firstSignal = load.mock.calls[0]![2];

    dispatch(Actions.viewport.pan(100));
    expect(firstSignal.aborted).toBe(false); // Still useful while panning
    dispatch(Actions.canvas.select(2));
    expect(firstSignal.aborted).toBe(true);
    failFirst(new Error('aborted'));
    await settle();

    expect(load.mock.calls[1]![1]).toBe(2);
    expect(onError.mock.calls).toEqual([[new Error('Server is down')]]);
  });
});
