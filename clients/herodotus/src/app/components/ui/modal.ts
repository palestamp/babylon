import { button, div, form, h3, label as labelElement } from '../base/dom-builder.js';

export interface Modal {
  element: HTMLElement;
  close: () => void;
}

/**
 * Show a dialog on top of the page. It closes with Escape or a click on the backdrop.
 */
export function openModal(config: { title: string; content: HTMLElement[]; onClose?: () => void }): Modal {
  const element = div({
    className: 'timeline-modal',
    children: [div({ children: [h3({ textContent: config.title }), ...config.content] })]
  });

  const handleKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      modal.close();
    }
  };

  const modal: Modal = {
    element,
    close: () => {
      if (!element.isConnected) return; // Already closed

      document.removeEventListener('keydown', handleKeyDown);
      element.remove();
      config.onClose?.();
    }
  };

  element.addEventListener('click', event => {
    if (event.target === element) modal.close();
  });
  document.addEventListener('keydown', handleKeyDown);
  document.body.appendChild(element);
  return modal;
}

/** A form control with its label */
export function field(text: string, ...controls: HTMLElement[]): HTMLElement {
  return div({ children: [labelElement({ textContent: text, children: controls })], className: 'modal-field' });
}

/**
 * Show a form in a dialog. The dialog closes once `onSubmit` succeeds. If it throws, the
 * dialog stays open with the user's input and shows the error message.
 */
export function openFormModal(config: {
  title: string;
  submitText: string;
  fields: HTMLElement[];
  onSubmit: (data: FormData) => Promise<void>;
}): Modal {
  const error = div({ className: 'form-error' });
  const submitButton = button({ type: 'submit', className: 'modal-primary-btn', textContent: config.submitText });
  const formElement = form({
    children: [
      ...config.fields,
      error,
      div({
        className: 'modal-buttons',
        children: [
          button({ type: 'button', className: 'cancel-btn', textContent: 'Cancel', onClick: () => modal.close() }),
          submitButton
        ]
      })
    ],
    onSubmit: async event => {
      event.preventDefault();
      error.textContent = '';
      submitButton.disabled = true; // Prevents saving twice
      try {
        await config.onSubmit(new FormData(formElement));
        modal.close();
      } catch (cause) {
        error.textContent = cause instanceof Error ? cause.message : 'Something went wrong';
      } finally {
        submitButton.disabled = false;
      }
    }
  });

  const modal = openModal({ title: config.title, content: [formElement] });
  const firstInput = formElement.querySelector('input');
  firstInput?.focus();
  firstInput?.select();
  return modal;
}

/** Read a required text value, ignoring surrounding spaces */
export function requiredText(data: FormData, name: string, message: string): string {
  const value = String(data.get(name) ?? '').trim();
  if (!value) throw new Error(message);
  return value;
}
