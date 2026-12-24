/**
 * Event Loader - keeps the loaded events in step with what the timeline shows
 *
 * This is the only place that decides when to load events. To make something else
 * trigger a load, add it to `selectQuery`.
 */

import type { EventRange } from '@app/types';
import type { AppState } from '@app/state/index.js';
import { useStateSelector } from '@app/state/index.js';
import type { IEventService } from './interfaces.js';

const DEBOUNCE_MS = 50;

/** The searches that decide which events belong to the selected canvas */
export function selectCanvasContents(state: AppState) {
  const canvasId = state.canvas.selectedId;
  return {
    canvasId,
    searches: state.savedSearch.items
      .filter(search => canvasId !== null && search.canvases.includes(canvasId))
      .map(({ id, query }) => ({ id, query }))
      .sort((a, b) => a.id - b.id),
  };
}

/** Everything that decides which events are needed. Without a canvas, all events in range are. */
function selectQuery(state: AppState) {
  const { startDate, endDate, pixelsPerMillisecond } = state.viewport;
  return { range: { startDate, endDate, pixelsPerMillisecond }, contents: selectCanvasContents(state) };
}

type Query = ReturnType<typeof selectQuery>;

export class EventLoader {
  private unsubscribe: (() => void) | undefined;
  private timeout: ReturnType<typeof setTimeout> | undefined;
  private request: AbortController | undefined;
  private canvasId: number | null = null;

  constructor(
    private eventService: IEventService,
    private onError: (error: Error) => void
  ) { }

  /** Load the current events and keep them up to date until `stop` is called */
  start(): void {
    this.unsubscribe = useStateSelector(selectQuery, query => this.schedule(query));
  }

  stop(): void {
    this.unsubscribe?.();
    clearTimeout(this.timeout);
    this.request?.abort();
  }

  private schedule(query: Query): void {
    // A reply for a slightly older range is still worth showing while panning,
    // but one for another canvas is wrong.
    if (query.contents.canvasId !== this.canvasId) {
      this.canvasId = query.contents.canvasId;
      this.request?.abort();
    }

    clearTimeout(this.timeout);
    this.timeout = setTimeout(() => this.load(query.range, query.contents.canvasId), DEBOUNCE_MS);
  }

  private async load(range: EventRange, canvasId: number | null): Promise<void> {
    this.request?.abort();
    const request = this.request = new AbortController();

    try {
      await this.eventService.loadEventsInRange(range, canvasId, request.signal);
    } catch (error) {
      if (!request.signal.aborted) this.onError(error as Error);
    }
  }
}
