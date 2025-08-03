import { test as base, expect } from '@playwright/test';

type TestFixtures = {
  authenticatedPage: any;
};

export const test = base.extend<TestFixtures>({
  authenticatedPage: async ({ page }, use) => {
    // Login helper
    async function login() {
      await page.goto('/admin/login/');
      await page.fill('input[name="username"]', 'admin');
      await page.fill('input[name="password"]', 'admin');
      await page.click('input[type="submit"]');
      
      // Wait for login to complete
      await page.waitForURL(/\/admin\//);
    }

    // Helper to create test event
    async function createTestEvent(title: string, description: string = '') {
      await page.goto('/herodotus/');
      await page.waitForSelector('#timeline-container', { state: 'visible' });
      
      await page.click('button:has-text("+ Add Event")');
      await expect(page.locator('.timeline-modal')).toBeVisible();
      
      await page.fill('input[name="title"]', title);
      await page.fill('textarea[name="description"]', description);
      
      const now = new Date();
      const endTime = new Date(now.getTime() + 60 * 60 * 1000);
      const formatDateTime = (date: Date) => date.toISOString().slice(0, 16);
      
      await page.fill('input[name="start_timestamp"]', formatDateTime(now));
      await page.fill('input[name="end_timestamp"]', formatDateTime(endTime));
      
      await page.click('button[type="submit"]');
      await expect(page.locator('.timeline-modal')).not.toBeVisible();
      
      // Wait for success toast and let it disappear
      await page.waitForSelector('.timeline-toast', { state: 'detached', timeout: 5000 });
      await page.waitForTimeout(500); // Give time for event to render
    }

    // Helper to wait for timeline to be ready
    async function waitForTimeline() {
      await page.goto('/herodotus/');
      await page.waitForSelector('#timeline-container', { state: 'visible' });
      // Give timeline time to initialize (max 5 seconds)
      await page.waitForTimeout(5000);
    }

    // Add helpers to page
    (page as any).login = login;
    (page as any).createTestEvent = createTestEvent;
    (page as any).waitForTimeline = waitForTimeline;

    await use(page);
  },
});

export { expect } from '@playwright/test';