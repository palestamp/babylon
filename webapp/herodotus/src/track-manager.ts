/**
 * Track management for timeline events - handles positioning and overlap prevention
 */

import type { Event, TimelineViewport, EventPosition } from './types.js';
import { toEpochMilli } from './date-utils.js';

interface TimeSegment {
  startTime: number;
  endTime: number;
}

export class TrackManager {
  private existingTrackAssignments: Map<number, number> = new Map();

  calculateEventPositions(events: Event[], viewport: TimelineViewport, trackHeight: number, trackMargin: number): EventPosition[] {
    const positions: EventPosition[] = [];
    const tracks: TimeSegment[][] = [];

    // First pass: Process existing events, preserving their track assignments
    events.forEach(event => {
      const trackIndex = this.existingTrackAssignments.get(event.id);
      if (trackIndex === undefined) {
        return;
      }

      const x = this.timeToPixel(event.startTime, viewport);
      const width = event.endTime ? this.timeToPixel(event.endTime, viewport) - x : 5;
      const y = trackIndex * (trackHeight + trackMargin);

      // Ensure tracks array is large enough and mark track as occupied
      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }
      tracks[trackIndex]!.push({
        startTime: event.startTime,
        endTime: event.endTime || event.startTime // Use startTime as endTime for instant events
      });

      positions.push({ x, y, width, height: trackHeight, event });
    });

    // Second pass: Process new events, finding available tracks
    events.forEach(event => {
      if (this.existingTrackAssignments.has(event.id)) {
        return;
      }

      const x = this.timeToPixel(event.startTime, viewport);
      const width = event.endTime ? this.timeToPixel(event.endTime, viewport) - x : 5; // 4px width for instant events

      // Find available track
      let trackIndex = 0;
      let segmentIndex = 0;

      while (trackIndex < tracks.length) {
        const track = tracks[trackIndex];
        if (!track) {
          break;
        }

        segmentIndex = this.findInsertionIndex(track, {
          startTime: event.startTime,
          endTime: event.endTime || event.startTime // Use startTime as endTime for instant events
        });
        if (segmentIndex >= 0) {
          break;
        }

        trackIndex++;
        segmentIndex = 0;
      }

      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }

      tracks[trackIndex]!.splice(segmentIndex, 0, {
        startTime: event.startTime,
        endTime: event.endTime || event.startTime // Use startTime as endTime for instant events
      });

      const y = trackIndex * (trackHeight + trackMargin);
      positions.push({ x, y, width, height: trackHeight, event });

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