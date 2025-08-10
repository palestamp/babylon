/**
 * Track management for timeline events - handles positioning and overlap prevention
 */

import type { Event, TimelineViewport, EventPosition } from './types.js';
import { toEpochMilli } from './date-utils.js';

interface TimeSegment {
  startCoord: number;
  endCoord: number;
}

export class TrackManager {
  private existingTrackAssignments: Map<number, number> = new Map();
  private canvasContext: CanvasRenderingContext2D;

  constructor() {
    const canvas = document.createElement('canvas')
    this.canvasContext = canvas.getContext('2d')!;
    this.canvasContext.font = '12px IBM Plex Sans';
  }

  measureTextWidth(text: string): number {
    return this.canvasContext.measureText(text).width;
  }

  getEventWidth(event: Event, viewport: TimelineViewport, x: number): number {
    if (event.eventType === "instant") {
      return this.measureTextWidth(event.title) + 12;
    }

    return event.endTime ? this.timeToPixel(event.endTime, viewport) - x : 5;
  }

  calculateEventPositions(events: Event[], viewport: TimelineViewport, trackHeight: number, trackMargin: number,): EventPosition[] {
    const positions: EventPosition[] = [];
    const tracks: TimeSegment[][] = [];

    // First pass: Process existing events, preserving their track assignments
    events.forEach(event => {
      if (event.eventType === 'instant') {
        this.removeEventAssignment(event.id);
        return;
      }

      const trackIndex = this.existingTrackAssignments.get(event.id);
      if (trackIndex === undefined) {
        return;
      }


      const x = this.timeToPixel(event.startTime, viewport) - 3;
      const width = this.getEventWidth(event, viewport, x);
      const y = trackIndex * (trackHeight + trackMargin);

      // Ensure tracks array is large enough and mark track as occupied
      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }

      tracks[trackIndex]?.push({
        startCoord: x,
        endCoord: x + width,
      })
      positions.push({ x, y, width, height: trackHeight, event });
    });

    // Second pass: Process new events, finding available tracks
    events.forEach(event => {
      if (this.existingTrackAssignments.has(event.id)) {
        return;
      }

      const x = this.timeToPixel(event.startTime, viewport);
      const width = this.getEventWidth(event, viewport, x);

      if (event.eventType === "background") {
        positions.push({ x, y: 0, width, height: trackHeight, event });
        return;
      }

      const segmentCandidate = {
        startCoord: event.eventType === 'instant' ? x - 3 : x,
        endCoord: x + width,
      }

      // Find available track
      let trackIndex = 0;
      let segmentIndex = 0;

      while (trackIndex < tracks.length) {
        const track = tracks[trackIndex];
        if (!track) {
          break;
        }

        segmentIndex = this.findInsertionIndex(track, segmentCandidate);
        if (segmentIndex >= 0) {
          break;
        }

        trackIndex++;
        segmentIndex = 0;
      }

      while (tracks.length <= trackIndex) {
        tracks.push([]);
      }

      tracks[trackIndex]!.splice(segmentIndex, 0, segmentCandidate);

      const y = trackIndex * (trackHeight + trackMargin);
      positions.push({ x, y, width, height: trackHeight, event });

      // Store the new track assignment
      this.existingTrackAssignments.set(event.id, trackIndex);
    });


    // set max height to all background events
    positions.forEach(position => {
      if (position.event.eventType === 'background') {
        position.height = tracks.length * (trackHeight + trackMargin);
      }
    })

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
    if (newSegment.startCoord > newSegment.endCoord) {
      return -1;
    }

    // Find where it should go
    let index = 0;
    while (index < segments.length && segments[index]!.startCoord < newSegment.startCoord) {
      index++;
    }

    // Check previous segment
    if (index > 0 && segments[index - 1]!.endCoord > newSegment.startCoord) {
      return -1;
    }

    // Check next segment
    if (index < segments.length && newSegment.endCoord > segments[index]!.startCoord) {
      return -1;
    }

    return index;
  }
}