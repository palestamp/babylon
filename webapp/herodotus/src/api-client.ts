/**
 * Django REST API client for timeline events
 */

import type { Event, EventCreateRequest, EventUpdateRequest, ApiResponse, ApiError } from './types.js';
import { LocalDateTime } from '@js-joda/core';
import { toISOString } from './date-utils.js';

export class ApiClient {
  private baseUrl: string;
  private csrfToken: string;

  constructor(baseUrl: string = '/herodotus/api') {
    this.baseUrl = baseUrl;
    this.csrfToken = this.getCSRFToken();
  }

  private getCSRFToken(): string {
    const cookie = document.cookie
      .split('; ')
      .find(row => row.startsWith('csrftoken='));

    if (cookie) {
      return cookie.split('=')[1];
    }

    // Fallback: look for CSRF token in meta tag or hidden input
    const metaToken = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]');
    if (metaToken) {
      return metaToken.content;
    }

    const hiddenInput = document.querySelector<HTMLInputElement>('input[name="csrfmiddlewaretoken"]');
    if (hiddenInput) {
      return hiddenInput.value;
    }

    console.warn('CSRF token not found');
    return '';
  }

  private async request<T>(
    url: string,
    options: RequestInit = {}
  ): Promise<T> {
    const defaultHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
    };

    if (this.csrfToken) {
      defaultHeaders['X-CSRFToken'] = this.csrfToken;
    }

    const config: RequestInit = {
      ...options,
      headers: {
        ...defaultHeaders,
        ...options.headers,
      },
      credentials: 'same-origin', // Include Django session cookies
    };

    try {

      const response = await fetch(`${this.baseUrl}${url}`, config);

      if (!response.ok) {
        const errorData: ApiError = await response.json().catch(() => ({
          detail: `HTTP ${response.status}: ${response.statusText}`
        }));
        throw new Error(errorData.detail || 'API request failed');
      }

      return await response.json();
    } catch (error) {
      console.error('API request failed:', error);
      throw error;
    }
  }

  async getEvents(params?: {
    start_date?: string;
    end_date?: string;
    ordering?: string;
    page?: string;
    url?: string;
  }): Promise<ApiResponse<Event>> {

    if (params?.url) {
      var newUrl = params.url;
      if (params.url.startsWith(this.baseUrl)) {
        newUrl = params.url.slice(this.baseUrl.length);
      }
      return this.request<ApiResponse<Event>>(newUrl);
    }

    const searchParams = new URLSearchParams();

    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== undefined) {
          searchParams.append(key, value.toString());
        }
      });
    }

    const query = searchParams.toString();
    const url = `/events/${query ? `?${query}` : ''}`;

    return this.request<ApiResponse<Event>>(url);
  }

  async getEvent(id: number): Promise<Event> {
    return this.request<Event>(`/events/${id}/`);
  }

  async createEvent(eventData: EventCreateRequest): Promise<Event> {
    return this.request<Event>('/events/', {
      method: 'POST',
      body: JSON.stringify(eventData),
    });
  }

  async updateEvent(id: number, eventData: EventUpdateRequest): Promise<Event> {
    return this.request<Event>(`/events/${id}/`, {
      method: 'PUT',
      body: JSON.stringify(eventData),
    });
  }

  async deleteEvent(id: number): Promise<void> {
    await this.request<void>(`/events/${id}/`, {
      method: 'DELETE',
    });
  }

  /**
   * Get events for a specific time range (viewport query)
   */
  async getEventsInRange(startDate: LocalDateTime, endDate: LocalDateTime): Promise<Event[]> {
    const start_date = toISOString(startDate);
    const end_date = toISOString(endDate);

    console.log(`Fetching events from ${start_date} to ${end_date}`);

    const events: Event[] = [];
    var response = await this.getEvents({
      start_date,
      end_date,
      ordering: 'start_timestamp'
    });
    events.push(...response.results);

    while (response.next) {
      const nextUrl = new URL(response.next);
      const relativePath = nextUrl.pathname + nextUrl.search;

      response = await this.getEvents({ url: relativePath });
      events.push(...response.results);
    }

    console.log(`Retrieved ${events.length} events`);
    return events;
  }
}