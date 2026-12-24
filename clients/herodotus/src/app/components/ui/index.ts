/**
 * Dialogs, notifications and controls
 */

export { openFormModal, field, requiredText } from './modal.js';
export { confirmDelete } from './confirmation-dialog.js';
export { openEventForm } from './event-form.js';
export { openEventDetails } from './event-details.js';
export { withToasts } from './with-toasts.js';

export interface ControlButtonConfig {
    text: string;
    onClick: () => void;
    className?: string;
}

export interface ToastConfig {
    message: string;
    type: 'success' | 'error' | 'info';
    duration?: number;
}

export interface NavigationControlsConfig {
    onTodayClick: () => void;
    onAddEventClick: () => void;
    onResetPositionsClick: () => void;
}

/**
 * Creates a control button with consistent styling and hover effects
 */
export function createControlButton(config: ControlButtonConfig): HTMLButtonElement {
    const button = document.createElement('button');
    button.textContent = config.text;
    button.className = config.className ?? "";

    button.addEventListener('click', config.onClick);

    return button;
}

/**
 * Creates navigation controls container with timeline action buttons
 */
export function createNavigationControls(config: NavigationControlsConfig): HTMLElement {
    const controlsContainer = document.createElement('div');
    controlsContainer.className = `navigation-controls`;
    // Create control buttons
    const todayButton = createControlButton({
        text: 'Today',
        onClick: config.onTodayClick,
        className: 'timeline-control-button',
    });

    const addButton = createControlButton({
        text: 'Add Event',
        onClick: config.onAddEventClick,
        className: 'timeline-control-button',
    });

    const resetPositioningButton = createControlButton({
        text: 'Reset Positions',
        onClick: config.onResetPositionsClick,
        className: 'timeline-control-button',
    });


    controlsContainer.appendChild(todayButton);
    controlsContainer.appendChild(addButton);
    controlsContainer.appendChild(resetPositioningButton);

    return controlsContainer;
}

/**
 * Creates a toast notification with auto-dismiss
 */
export function showToast(config: ToastConfig): void {
    const toast = document.createElement('div');
    toast.className = 'timeline-toast';

    const bgColor = config.type === 'success' ? '#28a745' :
        config.type === 'error' ? '#dc3545' : '#17a2b8';

    toast.style.cssText = `
    position: fixed;
    top: 20px;
    right: 20px;
    background: ${bgColor};
    color: white;
    padding: 12px 20px;
    z-index: 2000;
    font-size: 14px;
    max-width: 300px;
    opacity: 0;
    transform: translateX(100%);
    transition: all 0.3s ease;
  `;

    toast.textContent = config.message;
    document.body.appendChild(toast);

    // Animate in
    setTimeout(() => {
        toast.style.opacity = '1';
        toast.style.transform = 'translateX(0)';
    }, 10);

    // Auto remove after duration
    const duration = config.duration || 3000;
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100%)';
        setTimeout(() => toast.remove(), 300);
    }, duration);
}
