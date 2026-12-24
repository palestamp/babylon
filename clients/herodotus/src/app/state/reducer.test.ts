import { describe, expect, it } from 'vitest';
import type { Event } from '@app/types';
import { Actions } from './index.js';
import { createInitialState, reduce } from './reducer.js';

const event = (id: number, title: string, renderingType: Event['renderingType'] = 'event'): Event =>
  ({ id, title, description: '', type: 'instant', startTime: 0, endTime: null, renderingType });

function deepFreeze<T>(value: T): T {
  if (typeof value === 'object' && value !== null) {
    Object.values(value).forEach(deepFreeze);
    Object.freeze(value);
  }
  return value;
}

describe('reduce', () => {
  it('applies a session of actions without modifying the state or the payloads', () => {
    // Frozen objects throw when modified
    const run = [
      Actions.events.set([event(1, 'Marathon', 'marker'), event(2, 'Salamis')]),
      Actions.events.update(event(1, 'Battle of Marathon')),
      Actions.events.add(event(3, 'Plataea')),
      Actions.events.remove(2),
      Actions.canvas.set([{ id: 1, name: 'Greece' }, { id: 2, name: 'Persia' }]),
      Actions.canvas.select(2),
      Actions.canvas.update({ id: 1, name: 'Hellas' }),
      Actions.canvas.remove(2),
      Actions.savedSearch.setAll([{ id: 5, name: 'Wars', query: 'war', canvases: [] }]),
      Actions.savedSearch.connectToCanvas(5, 1),
      Actions.savedSearch.connectToCanvas(5, 3),
      Actions.savedSearch.disconnectFromCanvas(5, 3),
    ].reduce((state, action) => deepFreeze(reduce(state, deepFreeze(action))), deepFreeze(createInitialState()));

    expect(run.events.items.map(({ title, renderingType }) => [title, renderingType])).toEqual([
      ['Battle of Marathon', 'marker'], // The rendering type survives an update
      ['Plataea', 'event'],
    ]);
    expect(run.canvas).toMatchObject({ items: [{ id: 1, name: 'Hellas' }], selectedId: null });
    expect(run.savedSearch.items[0]!.canvases).toEqual([1]);
  });
});
