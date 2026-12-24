import type { Event, RenderingType } from '@app/types';
import { fromEpochMillis, toDate } from '@app/utils/date-utils.js';
import { button, div, p } from '../base/dom-builder.js';
import { openModal } from './modal.js';

export function openEventDetails(event: Event, actions: {
  onEdit: () => void;
  onDelete: () => void;
  /** Leave out when no canvas is selected: the rendering type is a setting of the canvas */
  onRenderingTypeChange?: (renderingType: RenderingType) => void;
}): void {
  const action = (className: string, textContent: string, run?: () => void) =>
    button({ type: 'button', className, textContent, onClick: () => { modal.close(); run?.(); } });
  const date = (name: string, millis: number | null) => {
    const strong = document.createElement('strong');
    strong.textContent = `${name}:`;
    return p({ children: [strong, ` ${millis === null ? '--' : toDate(fromEpochMillis(millis)).toLocaleString()}`] });
  };

  const { onRenderingTypeChange } = actions;
  const isMarker = event.renderingType === 'marker';
  const modal = openModal({
    title: event.title,
    content: [
      p({ textContent: event.description }),
      date('Start', event.startTime),
      date('End', event.endTime),
      div({
        className: 'modal-buttons',
        children: [
          action('close-btn', 'Close'),
          ...(onRenderingTypeChange
            ? [action('rendering-type-btn', isMarker ? 'Render as event' : 'Render as marker',
                () => onRenderingTypeChange(isMarker ? 'event' : 'marker'))]
            : []),
          action('edit-btn modal-primary-btn', 'Edit', actions.onEdit),
          action('delete-btn modal-danger-btn', 'Delete', actions.onDelete)
        ]
      })
    ]
  });
}
