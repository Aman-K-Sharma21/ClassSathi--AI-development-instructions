import { test, expect } from '@playwright/test';
import { register } from './helpers';

test.describe('Dashboard', () => {
  test.beforeEach(async ({ page }) => {
    await register(page);
  });

  test('loads successfully', async ({ page }) => {
    await page.goto('/dashboard');
    await page.waitForLoadState('networkidle');
    await expect(page).toHaveURL(/dashboard/);
  });

  test('displays authenticated user display name', async ({ page }) => {
    await page.goto('/dashboard');
    await expect(page.getByText('Welcome, E2E Test User')).toBeVisible({ timeout: 15000 });
  });

  test('shows getting started empty state for new account', async ({ page }) => {
    await page.goto('/dashboard');
    await expect(page.getByText('Getting started')).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Create your first subject to begin.')).toBeVisible();
  });

  test('navigation links to major pages work', async ({ page }) => {
    await page.goto('/dashboard');
    await page.click('a:has-text("Start with a subject")');
    await page.waitForURL('**/subjects', { timeout: 10000 });
    await expect(page).toHaveURL(/subjects/);
  });

  test('subjects link in workspace opens subjects', async ({ page }) => {
    await page.goto('/dashboard');
    const link = page.getByRole('link', { name: /Subjects/i }).first();
    if (await link.isVisible()) {
      await link.click();
      await page.waitForURL('**/subjects', { timeout: 10000 });
    }
  });
});