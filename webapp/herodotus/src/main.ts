/**
 * Main entry point for the timeline application
 */

import { TimelineContainer } from './timeline-container.js';
import type { Event } from './types.js';

export class TimelineApp {
  private timeline: TimelineContainer | null = null;
  private container: HTMLElement | null = null;

  constructor() {
    this.init();
  }

  private init(): void {
    // Wait for DOM to be ready
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => this.setupTimeline());
    } else {
      this.setupTimeline();
    }
  }

  private setupTimeline(): void {
    // Find the timeline container in the DOM
    this.container = document.getElementById('timeline-container');
    
    if (!this.container) {
      console.error('Timeline container not found. Make sure element with id="timeline-container" exists.');
      return;
    }

    // Initialize the timeline
    this.timeline = new TimelineContainer(this.container, {
      onViewportChange: (viewport) => {
        console.log('Viewport changed:', viewport);
      },
      onEventClick: (event) => {
        console.log('Event clicked:', event);
        this.showEventDetails(event);
      },
      onEventDoubleClick: (event) => {
        console.log('Event double-clicked:', event);
        this.editEvent(event);
      }
    });

    // Setup custom event handlers
    this.setupCustomEvents();
    
    // Setup UI controls
    this.setupControls();

    console.log('Timeline initialized successfully');
  }

  private setupCustomEvents(): void {
    if (!this.container || !this.timeline) return;

    // Handle add event context menu
    this.container.addEventListener('addEventAt', (event: any) => {
      const { time } = event.detail;
      this.showAddEventDialog(time);
    });
  }

  private setupControls(): void {
    // Add navigation controls
    this.addNavigationControls();
    
    // Add zoom controls
    this.addZoomControls();
  }

  private addNavigationControls(): void {
    const controlsContainer = document.createElement('div');
    controlsContainer.className = 'timeline-controls';
    controlsContainer.style.cssText = `
      position: absolute;
      top: 10px;
      right: 10px;
      display: flex;
      gap: 8px;
      z-index: 100;
    `;

    // Go to today button
    const todayButton = this.createControlButton('Today', () => {
      this.timeline?.goToToday();
    });

    // Add event button
    const addButton = this.createControlButton('+ Add Event', () => {
      this.showAddEventDialog();
    });

    controlsContainer.appendChild(todayButton);
    controlsContainer.appendChild(addButton);
    
    if (this.container) {
      this.container.appendChild(controlsContainer);
    }
  }

  private addZoomControls(): void {
    const zoomContainer = document.createElement('div');
    zoomContainer.className = 'timeline-zoom-controls';
    zoomContainer.style.cssText = `
      position: absolute;
      bottom: 10px;
      right: 10px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      z-index: 100;
    `;

    // Zoom in button
    const zoomInButton = this.createControlButton('+', () => {
      // This would trigger zoom in - for now just log
      console.log('Zoom in requested');
    });
    zoomInButton.style.width = '32px';
    zoomInButton.style.height = '32px';

    // Zoom out button
    const zoomOutButton = this.createControlButton('−', () => {
      // This would trigger zoom out - for now just log
      console.log('Zoom out requested');
    });
    zoomOutButton.style.width = '32px';
    zoomOutButton.style.height = '32px';

    zoomContainer.appendChild(zoomInButton);
    zoomContainer.appendChild(zoomOutButton);
    
    if (this.container) {
      this.container.appendChild(zoomContainer);
    }
  }

  private createControlButton(text: string, onClick: () => void): HTMLButtonElement {
    const button = document.createElement('button');
    button.textContent = text;
    button.style.cssText = `
      background: white;
      border: 1px solid #ccc;
      border-radius: 4px;
      padding: 6px 12px;
      font-size: 12px;
      cursor: pointer;
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
      transition: background-color 0.2s ease;
    `;
    
    button.addEventListener('mouseenter', () => {
      button.style.backgroundColor = '#f5f5f5';
    });
    
    button.addEventListener('mouseleave', () => {
      button.style.backgroundColor = 'white';
    });
    
    button.addEventListener('click', onClick);
    
    return button;
  }

  private showEventDetails(event: Event): void {
    // Create a simple modal to show event details
    const modal = this.createModal(`
      <h3>${this.escapeHtml(event.title)}</h3>
      <p><strong>Description:</strong> ${this.escapeHtml(event.description) || 'No description'}</p>
      <p><strong>Start:</strong> ${new Date(event.start_timestamp).toLocaleString()}</p>
      <p><strong>End:</strong> ${new Date(event.end_timestamp).toLocaleString()}</p>
      <div style="margin-top: 16px; display: flex; gap: 8px;">
        <button onclick="this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #f5f5f5; border: 1px solid #ccc; border-radius: 4px; cursor: pointer;">
          Close
        </button>
        <button onclick="window.timelineApp.editEvent(${event.id}); this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #4a90e2; color: white; border: 1px solid #4a90e2; border-radius: 4px; cursor: pointer;">
          Edit
        </button>
        <button onclick="window.timelineApp.deleteEvent(${event.id}); this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #dc3545; color: white; border: 1px solid #dc3545; border-radius: 4px; cursor: pointer;">
          Delete
        </button>
      </div>
    `);
    
    document.body.appendChild(modal);
  }

  private showAddEventDialog(defaultTime?: Date): void {
    const now = defaultTime || new Date();
    const endTime = new Date(now.getTime() + 60 * 60 * 1000); // Default 1 hour duration
    
    const modal = this.createModal(`
      <h3>Add New Event</h3>
      <form id="add-event-form" style="display: flex; flex-direction: column; gap: 12px;">
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Title:</label>
          <input type="text" name="title" required 
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Description:</label>
          <textarea name="description" rows="3"
                    style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px; resize: vertical;"></textarea>
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Start Time:</label>
          <input type="datetime-local" name="start_timestamp" required
                 value="${this.formatDatetimeLocal(now)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">End Time:</label>
          <input type="datetime-local" name="end_timestamp" required
                 value="${this.formatDatetimeLocal(endTime)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div style="display: flex; gap: 8px; margin-top: 8px;">
          <button type="button" onclick="this.closest('.timeline-modal').remove()" 
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc; border-radius: 4px; cursor: pointer;">
            Cancel
          </button>
          <button type="submit" 
                  style="padding: 8px 16px; background: #4a90e2; color: white; border: 1px solid #4a90e2; border-radius: 4px; cursor: pointer;">
            Add Event
          </button>
        </div>
      </form>
    `);
    
    // Handle form submission
    const form = modal.querySelector('#add-event-form') as HTMLFormElement;
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      this.handleAddEvent(form);
      modal.remove();
    });
    
    document.body.appendChild(modal);
    
    // Focus the title input
    const titleInput = modal.querySelector('input[name="title"]') as HTMLInputElement;
    titleInput.focus();
  }

  private async editEvent(eventOrId: Event | number): Promise<void> {
    let event: Event;
    
    // Get the event data
    if (typeof eventOrId === 'number') {
      try {
        event = await this.timeline?.getApiClient().getEvent(eventOrId);
      } catch (error) {
        console.error('Failed to load event:', error);
        this.showToast('Failed to load event data', 'error');
        return;
      }
    } else {
      event = eventOrId;
    }

    // Create edit modal with pre-populated form
    const startDate = new Date(event.start_timestamp);
    const endDate = new Date(event.end_timestamp);
    
    const modal = this.createModal(`
      <h3>Edit Event</h3>
      <form id="edit-event-form" style="display: flex; flex-direction: column; gap: 12px;">
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Title:</label>
          <input type="text" name="title" required value="${this.escapeHtml(event.title)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Description:</label>
          <textarea name="description" rows="3"
                    style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px; resize: vertical;">${this.escapeHtml(event.description)}</textarea>
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Start Time:</label>
          <input type="datetime-local" name="start_timestamp" required
                 value="${this.formatDatetimeLocal(startDate)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">End Time:</label>
          <input type="datetime-local" name="end_timestamp" required
                 value="${this.formatDatetimeLocal(endDate)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 4px;">
        </div>
        <div style="display: flex; gap: 8px; margin-top: 8px;">
          <button type="button" onclick="this.closest('.timeline-modal').remove()" 
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc; border-radius: 4px; cursor: pointer;">
            Cancel
          </button>
          <button type="submit" 
                  style="padding: 8px 16px; background: #28a745; color: white; border: 1px solid #28a745; border-radius: 4px; cursor: pointer;">
            Save Changes
          </button>
        </div>
      </form>
    `);
    
    // Handle form submission
    const form = modal.querySelector('#edit-event-form') as HTMLFormElement;
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      this.handleEditEvent(event.id, form);
      modal.remove();
    });
    
    document.body.appendChild(modal);
    
    // Focus the title input
    const titleInput = modal.querySelector('input[name="title"]') as HTMLInputElement;
    titleInput.focus();
    titleInput.select();
  }

  private async handleAddEvent(form: HTMLFormElement): Promise<void> {
    const formData = new FormData(form);
    
    const eventData = {
      title: formData.get('title') as string,
      description: formData.get('description') as string,
      start_timestamp: new Date(formData.get('start_timestamp') as string).toISOString(),
      end_timestamp: new Date(formData.get('end_timestamp') as string).toISOString(),
    };

    try {
      // Show loading state
      this.showToast('Creating event...', 'info');
      
      // Create the event via API
      const newEvent = await this.timeline?.getApiClient().createEvent(eventData);
      
      if (newEvent) {
        this.timeline?.addEvent(newEvent);
        this.showToast('Event created successfully!', 'success');
      }
      
    } catch (error) {
      console.error('Failed to create event:', error);
      this.showToast(`Failed to create event: ${error.message}`, 'error');
    }
  }

  private async handleEditEvent(eventId: number, form: HTMLFormElement): Promise<void> {
    const formData = new FormData(form);
    
    const eventData = {
      title: formData.get('title') as string,
      description: formData.get('description') as string,
      start_timestamp: new Date(formData.get('start_timestamp') as string).toISOString(),
      end_timestamp: new Date(formData.get('end_timestamp') as string).toISOString(),
    };

    try {
      // Show loading state
      this.showToast('Updating event...', 'info');
      
      // Update the event via API
      const updatedEvent = await this.timeline?.getApiClient().updateEvent(eventId, eventData);
      
      if (updatedEvent) {
        this.timeline?.updateEvent(updatedEvent);
        this.showToast('Event updated successfully!', 'success');
      }
      
    } catch (error) {
      console.error('Failed to update event:', error);
      this.showToast(`Failed to update event: ${error.message}`, 'error');
    }
  }

  private async deleteEvent(eventId: number): Promise<void> {
    // Show confirmation dialog
    const confirmed = await this.showConfirmationDialog(
      'Delete Event',
      'Are you sure you want to delete this event? This action cannot be undone.',
      'Delete',
      'danger'
    );

    if (!confirmed) {
      return;
    }

    try {
      // Show loading state
      this.showToast('Deleting event...', 'info');
      
      // Delete the event via API
      await this.timeline?.getApiClient().deleteEvent(eventId);
      
      // Remove from timeline
      this.timeline?.removeEvent(eventId);
      this.showToast('Event deleted successfully!', 'success');
      
    } catch (error) {
      console.error('Failed to delete event:', error);
      this.showToast(`Failed to delete event: ${error.message}`, 'error');
    }
  }

  private createModal(content: string): HTMLElement {
    const modal = document.createElement('div');
    modal.className = 'timeline-modal';
    modal.style.cssText = `
      position: fixed;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      background: rgba(0, 0, 0, 0.5);
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 1000;
    `;
    
    const modalContent = document.createElement('div');
    modalContent.style.cssText = `
      background: white;
      border-radius: 8px;
      padding: 24px;
      max-width: 500px;
      width: 90%;
      max-height: 80%;
      overflow-y: auto;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.2);
    `;
    modalContent.innerHTML = content;
    
    modal.appendChild(modalContent);
    
    // Close on backdrop click
    modal.addEventListener('click', (e) => {
      if (e.target === modal) {
        modal.remove();
      }
    });
    
    // Close on Escape key
    const escapeHandler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        modal.remove();
        document.removeEventListener('keydown', escapeHandler);
      }
    };
    document.addEventListener('keydown', escapeHandler);
    
    return modal;
  }

  private formatDatetimeLocal(date: Date): string {
    // Format date for datetime-local input
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    
    return `${year}-${month}-${day}T${hours}:${minutes}`;
  }

  private escapeHtml(text: string): string {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  private showToast(message: string, type: 'success' | 'error' | 'info' = 'info'): void {
    const toast = document.createElement('div');
    toast.className = 'timeline-toast';
    
    const bgColor = type === 'success' ? '#28a745' : type === 'error' ? '#dc3545' : '#17a2b8';
    
    toast.style.cssText = `
      position: fixed;
      top: 20px;
      right: 20px;
      background: ${bgColor};
      color: white;
      padding: 12px 20px;
      border-radius: 4px;
      z-index: 2000;
      font-size: 14px;
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
      max-width: 300px;
      opacity: 0;
      transform: translateX(100%);
      transition: all 0.3s ease;
    `;
    
    toast.textContent = message;
    document.body.appendChild(toast);
    
    // Animate in
    setTimeout(() => {
      toast.style.opacity = '1';
      toast.style.transform = 'translateX(0)';
    }, 10);
    
    // Auto remove after 3 seconds
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateX(100%)';
      setTimeout(() => toast.remove(), 300);
    }, 3000);
  }

  private showConfirmationDialog(
    title: string, 
    message: string, 
    confirmText: string = 'Confirm', 
    type: 'danger' | 'warning' | 'info' = 'info'
  ): Promise<boolean> {
    return new Promise((resolve) => {
      const confirmBgColor = type === 'danger' ? '#dc3545' : type === 'warning' ? '#ffc107' : '#17a2b8';
      const confirmTextColor = type === 'warning' ? '#000' : '#fff';
      
      const modal = this.createModal(`
        <h3>${this.escapeHtml(title)}</h3>
        <p style="margin: 16px 0; line-height: 1.4;">${this.escapeHtml(message)}</p>
        <div style="display: flex; gap: 8px; margin-top: 20px; justify-content: flex-end;">
          <button type="button" class="cancel-btn"
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc; border-radius: 4px; cursor: pointer;">
            Cancel
          </button>
          <button type="button" class="confirm-btn"
                  style="padding: 8px 16px; background: ${confirmBgColor}; color: ${confirmTextColor}; border: 1px solid ${confirmBgColor}; border-radius: 4px; cursor: pointer;">
            ${this.escapeHtml(confirmText)}
          </button>
        </div>
      `);
      
      const cancelBtn = modal.querySelector('.cancel-btn') as HTMLButtonElement;
      const confirmBtn = modal.querySelector('.confirm-btn') as HTMLButtonElement;
      
      const cleanup = () => {
        modal.remove();
      };
      
      cancelBtn.addEventListener('click', () => {
        cleanup();
        resolve(false);
      });
      
      confirmBtn.addEventListener('click', () => {
        cleanup();
        resolve(true);
      });
      
      // Close on backdrop click
      modal.addEventListener('click', (e) => {
        if (e.target === modal) {
          cleanup();
          resolve(false);
        }
      });
      
      // Close on Escape key
      const escapeHandler = (e: KeyboardEvent) => {
        if (e.key === 'Escape') {
          cleanup();
          resolve(false);
          document.removeEventListener('keydown', escapeHandler);
        }
      };
      document.addEventListener('keydown', escapeHandler);
      
      document.body.appendChild(modal);
      
      // Focus the confirm button
      confirmBtn.focus();
    });
  }

  public destroy(): void {
    this.timeline?.destroy();
    this.timeline = null;
    this.container = null;
  }
}

// Initialize the application when this module is loaded
const app = new TimelineApp();

// Make it globally available for debugging and modal interactions
(window as any).timelineApp = app;

// Export for use as a module
export default TimelineApp;