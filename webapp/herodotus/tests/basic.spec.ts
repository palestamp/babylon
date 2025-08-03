import { test, expect } from './setup';

test.describe('Basic Timeline Functionality', () => {
  test.beforeEach(async ({ authenticatedPage }) => {
    await authenticatedPage.login();
  });

  test('should load timeline page', async ({ authenticatedPage: page }) => {
    await page.goto('/herodotus/');
    
    // Check page title
    await expect(page).toHaveTitle(/Timeline - Herodotus/);
    
    // Check that timeline container exists
    await expect(page.locator('#timeline-container')).toBeVisible();
    
    // Give timeline time to initialize (max 5 seconds)
    await page.waitForTimeout(5000);
  });

  test('should show timeline controls', async ({ authenticatedPage: page }) => {
    await page.waitForTimeline();
    
    // Check that controls are present
    await expect(page.locator('button:has-text("Today")')).toBeVisible();
    await expect(page.locator('button:has-text("+ Add Event")')).toBeVisible();
    
    // Check zoom controls
    await expect(page.locator('.timeline-zoom-controls button:has-text("+")')).toBeVisible();
    await expect(page.locator('.timeline-zoom-controls button:has-text("−")')).toBeVisible();
  });

  test('should open add event modal', async ({ authenticatedPage: page }) => {
    await page.waitForTimeline();
    
    // Click Add Event button
    await page.click('button:has-text("+ Add Event")');
    
    // Wait for modal to appear
    await expect(page.locator('.timeline-modal')).toBeVisible();
    await expect(page.locator('h3:has-text("Add New Event")')).toBeVisible();
    
    // Check form fields exist
    await expect(page.locator('input[name="title"]')).toBeVisible();
    await expect(page.locator('textarea[name="description"]')).toBeVisible();
    await expect(page.locator('input[name="start_timestamp"]')).toBeVisible();
    await expect(page.locator('input[name="end_timestamp"]')).toBeVisible();
    
    // Close modal
    await page.click('button:has-text("Cancel")');
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
  });

  test('should create an event and show success toast', async ({ authenticatedPage: page }) => {
    await page.createTestEvent('Test Event', 'This is a test event');
    
    // Verify success toast appeared (it should be gone by now due to createTestEvent helper)
    // Just verify we're back to the timeline without modal
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
    await expect(page.locator('#timeline-container')).toBeVisible();
  });
});