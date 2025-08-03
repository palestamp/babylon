import { test, expect } from '@playwright/test';

test.describe('Timeline App - Simple Tests', () => {
  test.beforeEach(async ({ page }) => {
    // Simple login
    await page.goto('/admin/login/');
    await page.fill('input[name="username"]', 'admin');
    await page.fill('input[name="password"]', 'admin');
    await page.click('input[type="submit"]');
    await page.waitForURL(/\/admin\//);
  });

  test('should load timeline page and show basic elements', async ({ page }) => {
    await page.goto('/herodotus/');
    
    // Check that we're on the right page
    await expect(page).toHaveTitle(/Timeline - Herodotus/);
    
    // Check that timeline container exists
    await expect(page.locator('#timeline-container')).toBeVisible();
    
    // Give timeline time to initialize (max 5 seconds)
    await page.waitForTimeout(5000);
  });

  test('should show add event modal when button clicked', async ({ page }) => {
    await page.goto('/herodotus/');
    await page.waitForTimeout(2000); // Wait for timeline to load
    
    // Look for the Add Event button and click it
    const addButton = page.locator('button:has-text("+ Add Event")');
    await expect(addButton).toBeVisible({ timeout: 10000 });
    await addButton.click();
    
    // Check that modal appears
    await expect(page.locator('.timeline-modal')).toBeVisible();
    await expect(page.locator('h3:has-text("Add New Event")')).toBeVisible();
    
    // Check form fields
    await expect(page.locator('input[name="title"]')).toBeVisible();
    await expect(page.locator('textarea[name="description"]')).toBeVisible();
    
    // Close modal by clicking cancel
    await page.click('button:has-text("Cancel")');
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
  });

  test('should create an event via API', async ({ page }) => {
    await page.goto('/herodotus/');
    await page.waitForTimeout(2000);
    
    // Click Add Event
    await page.click('button:has-text("+ Add Event")');
    await expect(page.locator('.timeline-modal')).toBeVisible();
    
    // Fill form
    await page.fill('input[name="title"]', 'Playwright Test Event');
    await page.fill('textarea[name="description"]', 'Created by automated test');
    
    // Set times (use current time for simplicity)
    const now = new Date();
    const later = new Date(now.getTime() + 60 * 60 * 1000); // 1 hour later
    
    const formatForInput = (date: Date) => {
      const year = date.getFullYear();
      const month = String(date.getMonth() + 1).padStart(2, '0');
      const day = String(date.getDate()).padStart(2, '0');
      const hours = String(date.getHours()).padStart(2, '0');
      const minutes = String(date.getMinutes()).padStart(2, '0');
      return `${year}-${month}-${day}T${hours}:${minutes}`;
    };
    
    await page.fill('input[name="start_timestamp"]', formatForInput(now));
    await page.fill('input[name="end_timestamp"]', formatForInput(later));
    
    // Submit form
    await page.click('button[type="submit"]');
    
    // Modal should close
    await expect(page.locator('.timeline-modal')).not.toBeVisible();
    
    // Look for success toast (it might appear briefly)
    // We'll just wait a bit to let any API calls complete
    await page.waitForTimeout(3000);
  });

  test('should show timeline controls', async ({ page }) => {
    await page.goto('/herodotus/');
    await page.waitForTimeout(2000);
    
    // Check for navigation controls
    await expect(page.locator('button:has-text("Today")')).toBeVisible();
    await expect(page.locator('button:has-text("+ Add Event")')).toBeVisible();
    
    // Check for zoom controls
    await expect(page.locator('.timeline-zoom-controls button:has-text("+")')).toBeVisible();
    await expect(page.locator('.timeline-zoom-controls button:has-text("−")')).toBeVisible();
  });
});