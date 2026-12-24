import { button, div, p } from '../base/dom-builder.js';
import { openModal } from './modal.js';

/** Ask the user to confirm something destructive. Closing the dialog any other way means no. */
export function confirmDelete(title: string, message: string): Promise<boolean> {
  return new Promise(resolve => {
    let confirmed = false;
    const confirmButton = button({
      type: 'button',
      className: 'confirm-btn modal-danger-btn',
      textContent: 'Delete',
      onClick: () => {
        confirmed = true;
        modal.close();
      }
    });
    const modal = openModal({
      title,
      content: [
        p({ textContent: message }),
        div({
          className: 'modal-buttons modal-buttons-right',
          children: [
            button({ type: 'button', className: 'cancel-btn', textContent: 'Cancel', onClick: () => modal.close() }),
            confirmButton
          ]
        })
      ],
      onClose: () => resolve(confirmed)
    });
    confirmButton.focus();
  });
}
