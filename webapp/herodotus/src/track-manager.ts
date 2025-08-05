/**
 * Track management for timeline events - handles positioning and overlap prevention
 */

import type { Event, TimelineViewport, EventPosition } from './types.js';
import { parseISOString, toEpochMilli } from './date-utils.js';

interface TimeSegment {
  startTime: number;
  endTime: number;
}

export class TrackManager {
  private existingTrackAssignments: Map<number, number> = new Map();

  calculateEventPositions(events: Event[], viewport: TimelineViewport, trackHeight: number, trackMargin: number): EventPosition[] {
    const positions: EventPosition[] = [];
    const tracks: TimeSegment[][] = [];

    // Separate events into stable (already rendered) and new events
    const existingEvents: Event[] = [];
    const newEvents: Event[] = [];

    events.forEach(event => {
      if (this.existingTrackAssignments.has(event.id)) {
        existingEvents.push(event);
      } else {
        newEvents.push(event);
      }
    });

    // First pass: Process existing events, preserving their track assignments
    existingEvents.forEach(event => {
      const startDateTime = parseISOString(event.start_timestamp);
      const endDateTime = parseISOString(event.end_timestamp);
      const startTime = toEpochMilli(startDateTime);
      const endTime = toEpochMilli(endDateTime);
      const x = this.timeToPixel(startTime, viewport);
      const width = this.timeToPixel(endTime, viewport) - x;

      const trackIndex = this.existingTrackAssignments.get(event.id)!;
      const y = trackIndex * (trackHeight + trackMargin);

      // Ensure tracks array is large enough and mark track as occupied
      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }
      tracks[trackIndex]!.push({ startTime, endTime });

      positions.push({
        x,
        y,
        width,
        height: trackHeight,
        event
      });
    });

    // Second pass: Process new events, finding available tracks
    newEvents.forEach(event => {
      const startDateTime = parseISOString(event.start_timestamp);
      const endDateTime = parseISOString(event.end_timestamp);
      const startTime = toEpochMilli(startDateTime);
      const endTime = toEpochMilli(endDateTime);
      const x = this.timeToPixel(startTime, viewport);
      const width = this.timeToPixel(endTime, viewport) - x;

      // Find available track
      let trackIndex = 0;
      let segmentIndex = 0;

      while (trackIndex < tracks.length) {
        const track = tracks[trackIndex];
        if (!track) {
          break;
        }

        segmentIndex = this.findInsertionIndex(track, { startTime, endTime });
        if (segmentIndex >= 0) {
          break;
        }

        trackIndex++;
        segmentIndex = 0;
      }

      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }

      tracks[trackIndex]!.splice(segmentIndex, 0, { startTime, endTime });

      const y = trackIndex * (trackHeight + trackMargin);
      positions.push({
        x,
        y,
        width,
        height: trackHeight,
        event
      });

      // Store the new track assignment
      this.existingTrackAssignments.set(event.id, trackIndex);
    });

    return positions;
  }

  assignTrackForEvent(event: Event): number | null {
    return this.existingTrackAssignments.get(event.id) ?? null;
  }

  clearTrackAssignments(): void {
    this.existingTrackAssignments.clear();
  }

  removeEventAssignment(eventId: number): void {
    this.existingTrackAssignments.delete(eventId);
  }

  private timeToPixel(timestamp: number, viewport: TimelineViewport): number {
    const { startDate, pixelsPerMillisecond } = viewport;
    return (timestamp - toEpochMilli(startDate)) * pixelsPerMillisecond;
  }

  private findInsertionIndex(segments: TimeSegment[], newSegment: TimeSegment): number {
    // Validate
    if (newSegment.startTime > newSegment.endTime) {
      return -1;
    }

    // Find where it should go
    let index = 0;
    while (index < segments.length && segments[index]!.startTime < newSegment.startTime) {
      index++;
    }

    // Check previous segment
    if (index > 0 && segments[index - 1]!.endTime > newSegment.startTime) {
      return -1;
    }

    // Check next segment
    if (index < segments.length && newSegment.endTime > segments[index]!.startTime) {
      return -1;
    }

    return index;
  }
}