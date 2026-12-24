/**
 * Django REST API client for timeline events
 */

import type {
    Event,
    EventCreateRequest,
    EventUpdateRequest,
    Canvas,
    CanvasCreateRequest,
    CanvasUpdateRequest,
    SavedSearch,
    SavedSearchCreateRequest,
    SavedSearchUpdateRequest,
    ApiResponse,
    ApiError,
    EventType,
    RenderingType
} from '@app/types';
import { LocalDateTime, Duration } from '@js-joda/core';
import { toISOString, parseISOString, toEpochMillis } from './date-utils.js';


interface ApiEvent {
    id: number;
    title: string;
    event_type: string;
    start_timestamp_iso: string;
    end_timestamp_iso: string | null;
    description: string;
    rendering_type: string;
}


/**
 * Django REST Framework reports either { detail: "..." } or one list of messages per field
 */
function describeApiError(error: ApiError): string {
    if (error.detail) return error.detail;

    const messages = Object.entries(error).map(([field, value]) => {
        const text = Array.isArray(value) ? value.join(' ') : String(value);
        return field === 'non_field_errors' ? text : `${field}: ${text}`;
    });
    return messages.join('; ') || 'API request failed';
}

export class ApiClient {
    private baseUrl: string;
    private csrfToken: string | undefined;

    constructor(baseUrl: string = '/herodotus/api') {
        this.baseUrl = baseUrl;
        this.csrfToken = this.getCSRFToken();
    }

    async getEvent(id: number): Promise<Event> {
        const event = await this.request<any>(`/events/${id}/`);
        return this.convertEvent(event);
    }

    async createEvent(eventData: EventCreateRequest): Promise<Event> {
        const event = await this.request<any>('/events/', {
            method: 'POST',
            body: JSON.stringify(eventData),
        });
        return this.convertEvent(event);
    }

    async updateEvent(id: number, eventData: EventUpdateRequest): Promise<Event> {
        const event = await this.request<any>(`/events/${id}/`, {
            method: 'PUT',
            body: JSON.stringify(eventData),
        });
        return this.convertEvent(event);
    }

    async deleteEvent(id: number): Promise<void> {
        await this.request<void>(`/events/${id}/`, {
            method: 'DELETE',
        });
    }

    async searchEvents(params: {
        query?: string,
        startDate?: LocalDateTime,
        endDate?: LocalDateTime,
        minDuration?: Duration,
        canvasId?: number,
    }, signal?: AbortSignal): Promise<Event[]> {
        const serializedParams = {} as any;

        if (params.query) {
            serializedParams['search'] = params.query;
        }

        if (params.startDate) {
            serializedParams['start_date'] = toISOString(params.startDate);
        }

        if (params.endDate) {
            serializedParams['end_date'] = toISOString(params.endDate);
        }

        if (params.minDuration) {
            serializedParams['min_duration_min'] = params.minDuration.toMinutes();
        }

        if (params.canvasId) {
            serializedParams['canvas_id'] = params.canvasId;
        }

        return await this.paginateAll(
            (params) => this.getEvents(params, signal),
            serializedParams
        );
    }

    // Canvas methods
    async getCanvases(params?: {
        ordering?: string;
        url?: string;
    }): Promise<ApiResponse<Canvas>> {
        if (params?.url) {
            var newUrl = params.url;
            if (params.url.startsWith(this.baseUrl)) {
                newUrl = params.url.slice(this.baseUrl.length);
            }
            return await this.request<ApiResponse<Canvas>>(newUrl);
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
        const url = `/canvases/${query ? `?${query}` : ''}`;

        return await this.request<ApiResponse<Canvas>>(url);
    }

    async getCanvas(id: number): Promise<Canvas> {
        return await this.request<Canvas>(`/canvases/${id}/`);
    }

    async createCanvas(canvasData: CanvasCreateRequest): Promise<Canvas> {
        return await this.request<Canvas>('/canvases/', {
            method: 'POST',
            body: JSON.stringify(canvasData),
        });
    }

    async updateCanvas(id: number, canvasData: CanvasUpdateRequest): Promise<Canvas> {
        return await this.request<Canvas>(`/canvases/${id}/`, {
            method: 'PUT',
            body: JSON.stringify(canvasData),
        });
    }

    async deleteCanvas(id: number): Promise<void> {
        await this.request<void>(`/canvases/${id}/`, {
            method: 'DELETE',
        });
    }

    async getSavedSearches(params?: {
        canvas?: number;
        ordering?: string;
        url?: string;
    }): Promise<ApiResponse<SavedSearch>> {
        if (params?.url) {
            return await this.request<ApiResponse<SavedSearch>>(params.url);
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
        const url = `/saved-searches/${query ? `?${query}` : ''}`;

        return await this.request<ApiResponse<SavedSearch>>(url);
    }

    async getSavedSearch(id: number): Promise<SavedSearch> {
        return await this.request<SavedSearch>(`/saved-searches/${id}/`);
    }

    async createSavedSearch(savedSearchData: SavedSearchCreateRequest): Promise<SavedSearch> {
        return await this.request<SavedSearch>('/saved-searches/', {
            method: 'POST',
            body: JSON.stringify(savedSearchData),
        });
    }

    async updateSavedSearch(id: number, savedSearchData: SavedSearchUpdateRequest): Promise<SavedSearch> {
        return await this.request<SavedSearch>(`/saved-searches/${id}/`, {
            method: 'PUT',
            body: JSON.stringify(savedSearchData),
        });
    }

    async deleteSavedSearch(id: number): Promise<void> {
        await this.request<void>(`/saved-searches/${id}/`, {
            method: 'DELETE',
        });
    }

    async connectSavedSearchToCanvas(savedSearchId: number, canvasId: number): Promise<void> {
        await this.request<void>(`/saved-searches/${savedSearchId}/canvas/${canvasId}/connect/`, {
            method: 'POST',
        });
    }

    async disconnectSavedSearchFromCanvas(savedSearchId: number, canvasId: number): Promise<void> {
        await this.request<void>(`/saved-searches/${savedSearchId}/canvas/${canvasId}/disconnect/`, {
            method: 'DELETE',
        });
    }

    async paginateAll<T, P extends Record<string, any>>(
        fetcher: (params: P) => Promise<ApiResponse<T>>,
        initialParams: P
    ): Promise<T[]> {
        const results: T[] = [];
        let response = await fetcher(initialParams);
        results.push(...response.results);

        while (response.next) {
            let pu = URL.parse(response.next)!;
            let pathNameWithoutBase = pu.pathname.slice(this.baseUrl.length);

            response = await fetcher({ url: `${pathNameWithoutBase}${pu.search}` } as unknown as P);
            results.push(...response.results);
        }

        return results;
    }

    async setEventRenderingType(eventId: number, canvasId: number, renderingType: RenderingType): Promise<void> {
        await this.request<void>(`/events/${eventId}/canvas/${canvasId}/set-rendering-type/`, {
            method: 'POST',
            body: JSON.stringify({ rendering_type: renderingType }),
        });
    }

    async removeEventRenderingType(eventId: number, canvasId: number): Promise<void> {
        await this.request<void>(`/events/${eventId}/canvas/${canvasId}/remove-rendering-type/`, {
            method: 'DELETE',
        });
    }

    private async getEvents(params: {
        start_date?: string;
        end_date?: string;
        min_duration_min?: number;
        ordering?: string;
        search?: string;
        canvas_id?: number | null;
        url?: string;
    }, signal?: AbortSignal): Promise<ApiResponse<Event>> {
        const options: RequestInit = signal ? { signal } : {};
        if (params?.url) {
            const response = await this.request<ApiResponse<ApiEvent>>(params.url, options);
            return {
                ...response,
                results: response.results.map(event => this.convertEvent(event)),
            };
        }

        const searchParams = new URLSearchParams();

        Object.entries(params).forEach(([key, value]) => {
            if (value !== undefined && value !== null) {
                searchParams.append(key, value.toString());
            }
        });

        const query = searchParams.toString();
        const url = `/events/${query ? `?${query}` : ''}`;

        const response = await this.request<ApiResponse<ApiEvent>>(url, options);
        return {
            ...response,
            results: response.results.map(event => this.convertEvent(event)),
        };
    }

    private convertEvent(apiEvent: ApiEvent): Event {
        return {
            id: apiEvent.id,
            title: apiEvent.title,
            description: apiEvent.description,
            type: apiEvent.event_type as EventType,
            startTime: toEpochMillis(parseISOString(apiEvent.start_timestamp_iso)),
            endTime: apiEvent.end_timestamp_iso ? toEpochMillis(parseISOString(apiEvent.end_timestamp_iso)) : null,
            renderingType: apiEvent.rendering_type as RenderingType,
        };
    }

    private getCSRFToken(): string | undefined {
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
                throw new Error(describeApiError(errorData));
            }

            // Handle empty responses (e.g., 204 No Content for DELETE requests)
            if (response.status === 204 || response.headers.get('content-length') === '0') {
                return {} as T;
            }

            return await response.json();
        } catch (error) {
            if (!options.signal?.aborted) console.error('API request failed:', error);
            throw error;
        }
    }

}
