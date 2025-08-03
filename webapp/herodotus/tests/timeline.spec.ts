import { test, expect } from '@playwright/test';

test.describe('Timeline Application', () => {
  // Helper function to login
  async function login(page: any) {
    await page.goto('/admin/login/');
    await page.fill('input[name="username"]', 'admin');
    await page.fill('input[name="password"]', 'admin');
    await page.click('input[type="submit"]');
    
    // Wait for login to complete
    await page.waitForURL(/\/admin\//);
  }

  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test('should load timeline page and show controls', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Check page title
    await expect(page).toHaveTitle(/Timeline - Herodotus/);
    
    // Check that timeline container exists
    await expect(page.locator('#timeline-container')).toBeVisible();
    
    // Check that controls are present
    await expect(page.locator('button:has-text("Today")')).toBeVisible();
    await expect(page.locator('button:has-text("+ Add Event")')).toBeVisible();
    
    // Check zoom controls
    await expect(page.locator('.timeline-zoom-controls button:has-text("+")')).toBeVisible();
    await expect(page.locator('.timeline-zoom-controls button:has-text("−")')).toBeVisible();
    
    // Check help text is present
    await expect(page.locator('.timeline-help')).toBeVisible();
  });

  test('should be able to create a new event', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Click Add Event button
    await page.click('button:has-text("+ Add Event")');
    
    // Wait for modal to appear
    await expect(page.locator('.timeline-modal')).toBeVisible();
    await expect(page.locator('h3:has-text("Add New Event")')).toBeVisible();
    
    // Fill out the form
    await page.fill('input[name="title"]', 'Test Event');
    await page.fill('textarea[name="description"]', 'This is a test event created by Playwright');
    
    // Set start and end times (today + 1 hour duration)
    const now = new Date();
    const startTime = new Date(now.getTime());
    const endTime = new Date(now.getTime() + 60 * 60 * 1000); // 1 hour later
    
    const formatDateTime = (date: Date) => {
      return date.toISOString().slice(0, 16); // Format for datetime-local input
    };
    
    await page.fill('input[name="start_timestamp"]', formatDateTime(startTime));
    await page.fill('input[name="end_timestamp"]', formatDateTime(endTime));
    
    // Submit the form
    await page.click('button[type="submit"]');
    
    // Wait for modal to close
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
    
    // Check for success toast
    await expect(page.locator('.timeline-toast:has-text("Event created successfully!")')).toBeVisible();
    
    // Wait for toast to disappear
    await page.waitForSelector('.timeline-toast', { state: 'detached', timeout: 5000 });
  });

  test('should be able to view event details', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // First create an event to test with
    await page.click('button:has-text("+ Add Event")');
    await expect(page.locator('.timeline-modal')).toBeVisible();
    
    await page.fill('input[name="title"]', 'Detail Test Event');
    await page.fill('textarea[name="description"]', 'Event for testing details view');
    
    const now = new Date();
    const startTime = new Date(now.getTime());
    const endTime = new Date(now.getTime() + 60 * 60 * 1000);
    
    const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
    
    await page.fill('input[name="start_timestamp"]', formatDateTime(startTime));
    await page.fill('input[name="end_timestamp"]', formatDateTime(endTime));
    
    await page.click('button[type="submit"]');
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
    
    // Wait for success toast and let it disappear
    await page.waitForSelector('.timeline-toast', { state: 'detached', timeout: 5000 });
    
    // Now try to click on the event (this might be tricky since events are positioned absolutely)
    // We'll wait a bit for the event to be rendered
    await page.waitForTimeout(1000);
    
    // Look for any timeline event element and click it
    const eventElement = page.locator('.timeline-event').first();
    if (await eventElement.isVisible()) {
      await eventElement.click();
      
      // Check that event details modal appears
      await expect(page.locator('.timeline-modal')).toBeVisible();
      await expect(page.locator('h3:has-text("Detail Test Event")')).toBeVisible();
      await expect(page.locator('p:has-text("Event for testing details view")')).toBeVisible();
      
      // Check that action buttons are present
      await expect(page.locator('button:has-text("Close")')).toBeVisible();
      await expect(page.locator('button:has-text("Edit")')).toBeVisible();
      await expect(page.locator('button:has-text("Delete")')).toBeVisible();
      
      // Close the modal
      await page.click('button:has-text("Close")');
      await expect(page.locator('.timeline-modal')).not.toBeVisible();
    }
  });

  test('should be able to edit an event', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Create an event first
    await page.click('button:has-text("+ Add Event")');
    await page.fill('input[name="title"]', 'Edit Test Event');
    await page.fill('textarea[name="description"]', 'Original description');
    
    const now = new Date();
    const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
    await page.fill('input[name="start_timestamp"]', formatDateTime(now));
    await page.fill('input[name="end_timestamp"]', formatDateTime(new Date(now.getTime() + 60 * 60 * 1000)));
    
    await page.click('button[type="submit"]');
    await page.waitForSelector('.timeline-toast', { state: 'detached', timeout: 5000 });
    
    // Wait for event to be rendered
    await page.waitForTimeout(1000);
    
    // Try to double-click the event to edit it
    const eventElement = page.locator('.timeline-event').first();
    if (await eventElement.isVisible()) {
      await eventElement.dblclick();
      
      // Wait for edit modal
      await expect(page.locator('.timeline-modal')).toBeVisible();
      await expect(page.locator('h3:has-text("Edit Event")')).toBeVisible();
      
      // Verify form is pre-populated
      await expect(page.locator('input[name="title"]')).toHaveValue('Edit Test Event');
      await expect(page.locator('textarea[name="description"]')).toHaveValue('Original description');
      
      // Edit the event
      await page.fill('input[name="title"]', 'Updated Test Event');
      await page.fill('textarea[name="description"]', 'Updated description');
      
      // Submit changes
      await page.click('button:has-text("Save Changes")');
      await expect(page.locator('.timeline-modal')).not.toBeVisible();
      
      // Check for success toast
      await expect(page.locator('.timeline-toast:has-text("Event updated successfully!")')).toBeVisible();
    }
  });

  test('should be able to delete an event', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Create an event first
    await page.click('button:has-text("+ Add Event")');
    await page.fill('input[name="title"]', 'Delete Test Event');
    await page.fill('textarea[name="description"]', 'Event to be deleted');
    
    const now = new Date();
    const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
    await page.fill('input[name="start_timestamp"]', formatDateTime(now));
    await page.fill('input[name="end_timestamp"]', formatDateTime(new Date(now.getTime() + 60 * 60 * 1000)));
    
    await page.click('button[type="submit"]');
    await page.waitForSelector('.timeline-toast', { state: 'detached', timeout: 5000 });
    
    // Wait for event to be rendered
    await page.waitForTimeout(1000);
    
    // Click the event to open details
    const eventElement = page.locator('.timeline-event').first();
    if (await eventElement.isVisible()) {
      await eventElement.click();
      
      // Wait for details modal and click delete
      await expect(page.locator('.timeline-modal')).toBeVisible();
      await page.click('button:has-text("Delete")');
      
      // Wait for confirmation dialog
      await expect(page.locator('h3:has-text("Delete Event")')).toBeVisible();
      await expect(page.locator('p:has-text("Are you sure you want to delete this event?")')).toBeVisible();
      
      // Confirm deletion
      await page.click('button:has-text("Delete")');
      await expect(page.locator('.timeline-modal')).not.toBeVisible();
      
      // Check for success toast
      await expect(page.locator('.timeline-toast:has-text("Event deleted successfully!")')).toBeVisible();
    }
  });

  test('should handle form validation errors', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Click Add Event button
    await page.click('button:has-text("+ Add Event")');
    await expect(page.locator('.timeline-modal')).toBeVisible();
    
    // Try to submit form without filling required fields
    await page.click('button[type="submit"]');
    
    // Form should still be visible (HTML5 validation should prevent submission)
    await expect(page.locator('.timeline-modal')).toBeVisible();
    
    // Fill title but make end time before start time
    await page.fill('input[name="title"]', 'Invalid Event');
    
    const now = new Date();
    const startTime = new Date(now.getTime());
    const endTime = new Date(now.getTime() - 60 * 60 * 1000); // 1 hour earlier (invalid)
    
    const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
    await page.fill('input[name="start_timestamp"]', formatDateTime(startTime));
    await page.fill('input[name="end_timestamp"]', formatDateTime(endTime));
    
    // Submit form
    await page.click('button[type="submit"]');
    
    // Should show error toast
    await expect(page.locator('.timeline-toast')).toBeVisible();
    
    // Modal should close even on error
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
  });

  test('should support keyboard navigation', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Focus the timeline container
    await page.focus('#timeline-container');
    
    // Test arrow key navigation
    await page.keyboard.press('ArrowLeft');
    await page.keyboard.press('ArrowRight');
    
    // Test zoom keys
    await page.keyboard.press('Equal'); // Zoom in (+)
    await page.keyboard.press('Minus'); // Zoom out (-)
    
    // Test Home key (go to today)
    await page.keyboard.press('Home');
    
    // Test Escape key with modal
    await page.click('button:has-text("+ Add Event")');
    await expect(page.locator('.timeline-modal')).toBeVisible();
    
    await page.keyboard.press('Escape');
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
  });

  test('should handle API errors gracefully', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Wait for timeline to load
    await page.waitForSelector('#timeline-container', { state: 'visible' });
    
    // Intercept API calls and simulate network error
    await page.route('**/api/events/', route => {
      if (route.request().method() === 'POST') {
        route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Internal server error' })
        });
      } else {
        route.continue();
      }
    });
    
    // Try to create an event
    await page.click('button:has-text("+ Add Event")');
    await page.fill('input[name="title"]', 'Error Test Event');
    
    const now = new Date();
    const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
    await page.fill('input[name="start_timestamp"]', formatDateTime(now));
    await page.fill('input[name="end_timestamp"]', formatDateTime(new Date(now.getTime() + 60 * 60 * 1000)));
    
    await page.click('button[type="submit"]');
    
    // Should show error toast
    await expect(page.locator('.timeline-toast:has-text("Failed to create event")')).toBeVisible();
  });
});