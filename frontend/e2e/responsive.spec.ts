import { test, expect } from '@playwright/test';
import { register } from './helpers';

const viewports = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'tablet', width: 900, height: 900 },
  { name: 'mobile', width: 390, height: 844 },
];

for (const vp of viewports) {
  test.describe(`Responsive - ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test('login page no horizontal overflow', async ({ page }) => {
      await page.goto('/login');
      await page.waitForLoadState('networkidle');
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
    });

    test('register page no horizontal overflow', async ({ page }) => {
      await page.goto('/register');
      await page.waitForLoadState('networkidle');
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
    });
  });
}

for (const vp of viewports) {
  test.describe(`Responsive authenticated - ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test.beforeEach(async ({ page }) => {
      await register(page);
    });

    test('dashboard no horizontal overflow', async ({ page }) => {
      await page.goto('/dashboard');
      await page.waitForLoadState('networkidle');
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
    });

    test('subjects page no horizontal overflow', async ({ page }) => {
      await page.goto('/subjects');
      await page.waitForLoadState('networkidle');
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
    });

    test('subject lectures page no horizontal overflow', async ({ page }) => {
      await page.goto('/subjects');
      await page.waitForLoadState('networkidle');
      const link = page.getByRole('link', { name: 'Open lectures' }).first();
      if (await link.isVisible()) {
        await link.click();
        await page.waitForLoadState('networkidle');
        const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
        const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
        expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
      }
    });

    test('create subject dialog fits viewport', async ({ page }) => {
      await page.goto('/subjects');
      await page.waitForLoadState('networkidle');
      await page.click('button:has-text("Create subject")');
      const dialog = page.locator('[role="dialog"]').first();
      await expect(dialog).toBeVisible({ timeout: 10000 });
      const box = await dialog.boundingBox();
      if (box) {
        expect(box.x + box.width).toBeLessThanOrEqual(vp.width + 2);
      }
    });
  });
}

test.describe('Theme checks', () => {
  test('dark theme dashboard renders', async ({ page }) => {
    await register(page);
    await page.goto('/dashboard');
    await page.evaluate(() => document.documentElement.classList.add('dark'));
    await page.waitForTimeout(500);
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
    expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2);
  });
});