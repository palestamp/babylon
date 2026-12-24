/**
 * Event Service - loads and changes events, and keeps the store in step
 */

import type { Event, EventCreateRequest, EventFormData, EventRange, RenderingType } from '@app/types';
import type { IEventService } from './interfaces.js';
import type { ApiClient } from '@app/utils/api-client.js';
import type { IViewportService } from '@app/utils/viewport-service.js';
import { ServiceError } from './service-error.js';
import { dispatch, Actions } from '@app/state/index.js';
import { Duration } from '@js-joda/core';
import { fromEpochMillis } from '@app/utils/date-utils.js';

export class EventService implements IEventService {
  constructor(
    private apiClient: ApiClient,
    private viewportService: IViewportService
  ) { }

  async createEvent(formData: EventFormData): Promise<Event> {
    try {
      const event = await this.apiClient.createEvent(this.toApiFormat(formData));
      dispatch(Actions.events.add(event));
      return event;
    } catch (error) {
      throw new ServiceError('Failed to create event', error);
    }
  }

  async updateEvent(eventId: number, formData: EventFormData): Promise<Event> {
    try {
      const event = await this.apiClient.updateEvent(eventId, { id: eventId, ...this.toApiFormat(formData) });
      dispatch(Actions.events.update(event));
      return event;
    } catch (error) {
      throw new ServiceError('Failed to update event', error);
    }
  }

  async deleteEvent(eventId: number): Promise<void> {
    try {
      await this.apiClient.deleteEvent(eventId);
      dispatch(Actions.events.remove(eventId));
    } catch (error) {
      throw new ServiceError('Failed to delete event', error);
    }
  }

  async loadEvent(eventId: number): Promise<Event> {
    try {
      return await this.apiClient.getEvent(eventId);
    } catch (error) {
      throw new ServiceError('Failed to load event', error);
    }
  }

  async loadEventsInRange(range: EventRange, canvasId: number | null, signal: AbortSignal): Promise<void> {
    try {
      const bounds = this.viewportService.calculateEventLoadingBounds(range, 0.5);
      const events = await this.apiClient.searchEvents({
        startDate: fromEpochMillis(bounds.startTime),
        endDate: fromEpochMillis(bounds.endTime),
        minDuration: Duration.ofMillis(bounds.minEventDurationMillis),
        ...(canvasId !== null && { canvasId }),
      }, signal);
      if (signal.aborted) return;

      dispatch(Actions.events.set(events));
    } catch (error) {
      throw new ServiceError('Failed to load events', error);
    }
  }

  async setEventRenderingType(eventId: number, canvasId: number, renderingType: RenderingType): Promise<void> {
    try {
      if (renderingType === 'marker') {
        await this.apiClient.setEventRenderingType(eventId, canvasId, renderingType);
      } else {
        // 'event' is the default, so the backend stores nothing for it
        await this.apiClient.removeEventRenderingType(eventId, canvasId);
      }
      dispatch(Actions.events.setRenderingType(eventId, renderingType));
    } catch (error) {
      throw new ServiceError('Failed to change how the event is shown', error);
    }
  }

  private toApiFormat(formData: EventFormData): EventCreateRequest {
    return {
      ...formData,
      description: formData.description || '',
      end_timestamp_iso: formData.end_timestamp_iso || ''
    };
  }
}
