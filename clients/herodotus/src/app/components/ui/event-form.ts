import type { Event, EventFormData } from '@app/types';
import { LocalDateTime } from '@js-joda/core';
import {
  formatDateRangeForDisplay,
  fromEpochMillis,
  parseDateOrRange,
  toISOString
} from '@app/utils/date-utils.js';
import { div, input, label, textarea } from '../base/dom-builder.js';
import { field, openFormModal, requiredText } from './modal.js';

type Dates = Pick<EventFormData, 'start_timestamp_iso' | 'end_timestamp_iso'>;

function parseDates(eventType: string, text: string): Dates {
  const { start, end } = parseDateOrRange(text);
  if (eventType === 'instant' && end) {
    throw new Error('Instant events cannot have an end date. Use a single date.');
  }
  if (eventType === 'continuous' && !end) {
    throw new Error('Continuous events require a date range (e.g., "1 April 2021 – 15 April 2021")');
  }
  return { start_timestamp_iso: toISOString(start), end_timestamp_iso: end ? toISOString(end) : '' };
}

/** Open the form to edit `event`, or to add a new one when there is none */
export function openEventForm(onSubmit: (data: EventFormData) => Promise<void>, event?: Event): void {
  const start = event ? fromEpochMillis(event.startTime) : LocalDateTime.now();
  const end = event ? (event.endTime ? fromEpochMillis(event.endTime) : null) : start.plusHours(1);
  const selectedType = event?.type ?? 'continuous';

  const typeOption = (value: EventFormData['event_type'], text: string) => {
    const radio = input({ type: 'radio', name: 'event_type', value, checked: value === selectedType });
    radio.addEventListener('change', updatePreview);
    return { radio, element: label({ className: 'modal-radio', children: [radio, text] }) };
  };
  const types = [typeOption('continuous', 'Continuous'), typeOption('instant', 'Instant')];

  const dateInput = input({
    type: 'text',
    name: 'date_input',
    required: true,
    value: formatDateRangeForDisplay(start, end),
    placeholder: 'e.g., 1 April 2021 or 1 April 2021 – 15 April 2021'
  });
  dateInput.addEventListener('input', updatePreview);
  const preview = div({ className: 'date-preview' });

  function updatePreview(): void {
    preview.classList.remove('is-invalid');
    preview.textContent = '';
    if (!dateInput.value.trim()) return;

    try {
      const eventType = types.find(({ radio }) => radio.checked)?.radio.value ?? '';
      const dates = parseDates(eventType, dateInput.value);
      preview.textContent = dates.end_timestamp_iso
        ? `Start: ${dates.start_timestamp_iso} | End: ${dates.end_timestamp_iso}`
        : `Date: ${dates.start_timestamp_iso}`;
    } catch (error) {
      preview.classList.add('is-invalid');
      preview.textContent = (error as Error).message;
    }
  }
  updatePreview();

  openFormModal({
    title: event ? 'Edit Event' : 'Add New Event',
    submitText: event ? 'Save Changes' : 'Add Event',
    fields: [
      field('Title:', input({ type: 'text', name: 'title', required: true, value: event?.title ?? '' })),
      field('Description:', textarea({ name: 'description', rows: 3, value: event?.description ?? '' })),
      div({
        className: 'modal-field',
        children: [div({ className: 'modal-label', textContent: 'Event Type:' }), ...types.map(({ element }) => element)]
      }),
      div({
        className: 'modal-field',
        children: [
          field('Date:', dateInput),
          div({
            className: 'date-hint',
            textContent: 'Single date or range: 1 April 2021, 1 April 2021 – 15 April 2021, 640 BC – 330 BC'
          }),
          preview
        ]
      })
    ],
    onSubmit: data => {
      const eventType = data.get('event_type') as EventFormData['event_type'];
      return onSubmit({
        title: requiredText(data, 'title', 'Title is required'),
        description: String(data.get('description') ?? ''),
        event_type: eventType,
        ...parseDates(eventType, String(data.get('date_input') ?? ''))
      });
    }
  });
}
