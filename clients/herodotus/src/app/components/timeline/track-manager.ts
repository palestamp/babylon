import type {
  Event,
  TimelineViewport,
  EventPosition,
  EventId,
} from '@app/types';
import type { IViewportService } from '@app/utils/viewport-service.js';


export class TrackManager {
  private existingTrackAssignments: Map<EventId, number> = new Map();
  private dimensionMapper = new ViewportDimensionMapper();
  private tracks: TimeSegment[][] = [];
  private viewportService: IViewportService;

  constructor(viewportService: IViewportService) {
    this.viewportService = viewportService;
  }

  /**
   * Check if event is potentially visible in viewport (with buffer)
   * This is a fast time-based check before expensive position calculations
   */
  private isEventPotentiallyVisible(event: Event, visibleBounds: { startTime: number; endTime: number }): boolean {
    const eventStart = event.startTime;
    const eventEnd = event.endTime || event.startTime; // instant events use startTime as end

    // Event is potentially visible if it overlaps with the visible time range
    return eventStart <= visibleBounds.endTime && eventEnd >= visibleBounds.startTime;
  }

  clear(assignments: boolean = false): this {
    this.tracks = []; //TODO: is it sufficient clearing in JS?
    if (assignments) {
      this.existingTrackAssignments = new Map();
    }
    return this;
  }

  totalTracks(): number {
    return this.tracks.length;
  }

  removeTrackAssignment(eventId: EventId): void {
    this.existingTrackAssignments.delete(eventId);
  }

  hasTrackAssignment(eventId: EventId): boolean {
    return this.existingTrackAssignments.has(eventId);
  }

  calculateEventPositionsV2(events: Event[], viewport: TimelineViewport, saveTrackAssignments?: (e: Event) => boolean): EventPosition[] {
    const positions: EventPosition[] = [];

    // Calculate visible time bounds once for this render cycle using ViewportService
    const visibleBounds = this.viewportService.calculateVisibleTimeBounds(viewport);

    // Filter events early - only process potentially visible events
    const potentiallyVisibleEvents = events.filter(event =>
      this.isEventPotentiallyVisible(event, visibleBounds)
    );

    potentiallyVisibleEvents.forEach(event => {
      const position = this.positionEvent(this.tracks, viewport, event);
      positions.push(position);

      if (saveTrackAssignments && saveTrackAssignments(position.event)) {
        this.existingTrackAssignments.set(position.event.id, position.trackIndex);
      }
    });

    return positions;
  }

  private positionEvent(tracks: TimeSegment[][], viewport: TimelineViewport, event: Event): EventPosition {
    const existingTrackIndex = this.existingTrackAssignments.get(event.id);
    const { x, width } = this.dimensionMapper.getEventXDimension(viewport, event);
    const candidate = toPositionRequest(x, width);
    const { trackIndex, segmentIndex } = findInsertionPosition(tracks, candidate, existingTrackIndex);
    insertSegment(tracks, trackIndex, segmentIndex, candidate);
    return { x, width, trackIndex, event };
  }
}

interface TimeSegment {
  startCoord: number;
  endCoord: number;
}

class ViewportDimensionMapper {
  private canvasContext: CanvasRenderingContext2D;

  constructor() {
    const canvas = document.createElement('canvas')
    this.canvasContext = canvas.getContext('2d')!;
    this.canvasContext.font = '12px IBM Plex Sans';
  }

  measureTextWidth(text: string): number {
    return this.canvasContext.measureText(text).width;
  }

  getEventWidth(viewport: TimelineViewport, event: Event, x: number): number {
    if (event.type === "instant") {
      return this.measureTextWidth(event.title) + 12;
    }

    return event.endTime ? this.timeToPixel(viewport, event.endTime) - x : 0;
  }

  timeToPixel(viewport: TimelineViewport, timestamp: number): number {
    const { startDate, pixelsPerMillisecond } = viewport;
    return (timestamp - startDate) * pixelsPerMillisecond;
  }

  getEventXDimension(viewport: TimelineViewport, event: Event): { x: number, width: number } {
    const x = this.timeToPixel(viewport, event.startTime);
    const width = this.getEventWidth(viewport, event, x);
    return { x, width };
  }
}


function toPositionRequest(x: number, width: number, margin: number = -0.5): TimeSegment {
  return {
    startCoord: x - margin,
    endCoord: x + width + margin,
  };
}


function insertSegment(tracks: TimeSegment[][], trackIndex: number, segmentIndex: number | null, newSegment: TimeSegment) {
  while (tracks.length <= trackIndex) {
    tracks.push([]);
  }

  if (segmentIndex === null) {
    tracks[trackIndex]!.push(newSegment);
  } else {
    tracks[trackIndex]!.splice(segmentIndex, 0, newSegment);
  }
}


function findInsertionPosition(tracks: TimeSegment[][], candidate: TimeSegment, trackIndex = 0): { trackIndex: number, segmentIndex: number } {
  let segmentIndex = 0;

  while (trackIndex < tracks.length) {
    const track = tracks[trackIndex];
    if (!track) {
      break;
    }

    segmentIndex = findInsertionIndex(track, candidate);
    if (segmentIndex >= 0) {
      break;
    }

    trackIndex++;
    segmentIndex = 0;
  }

  return { trackIndex, segmentIndex };
}


function findInsertionIndex(segments: TimeSegment[], newSegment: TimeSegment): number {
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
