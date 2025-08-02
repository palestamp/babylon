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
      <h3>${event.title}</h3>
      <p><strong>Description:</strong> ${event.description || 'No description'}</p>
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

  private editEvent(eventOrId: Event | number): void {
    // This would open an edit dialog similar to add event
    console.log('Edit event:', eventOrId);
    // For now, just show a placeholder
    const modal = this.createModal(`
      <h3>Edit Event</h3>
      <p>Edit functionality will be implemented here.</p>
      <button onclick="this.closest('.timeline-modal').remove()" 
              style="padding: 6px 12px; background: #f5f5f5; border: 1px solid #ccc; border-radius: 4px; cursor: pointer;">
        Close
      </button>
    `);
    document.body.appendChild(modal);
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
      // This would actually create the event via API
      console.log('Would create event:', eventData);
      
      // For now, just add a mock event to the timeline
      const mockEvent: Event = {
        id: Date.now(), // Mock ID
        ...eventData,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString()
      };
      
      this.timeline?.addEvent(mockEvent);
      
    } catch (error) {
      console.error('Failed to create event:', error);
      alert('Failed to create event. Please try again.');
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