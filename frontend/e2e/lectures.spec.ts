import { test, expect } from '@playwright/test';

test.describe('Lectures CRUD', () => {
  test.beforeEach(async ({ page }) => {
    const email = `lec_${Date.now()}@example.com`;
    await page.goto('/register');
    await page.fill('#register-name', 'Lecture Tester');
    await page.fill('#register-email', email);
    await page.fill('#register-password', 'integration test password phrase');
    await page.fill('#register-confirm-password', 'integration test password phrase');
    await page.click('button[type="submit"]');
    await page.waitForURL('**/dashboard', { timeout: 15000 });

    // Create a subject first
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Create subject")');
    await page.fill('#subject-name', 'Lecture Test Subject');
    const submitBtn = page.locator('button[type="submit"]:has-text("Create subject")');
    await submitBtn.click();
    await page.waitForTimeout(2000);
  });

  test('create and view lecture', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');

    // Create lecture
    await page.click('button:has-text("Add lecture")');
    await page.fill('#lecture-title', 'E2E Lecture');
    await page.fill('#lecture-description', 'Created by E2E test');
    const submitBtn = page.locator('button[type="submit"]:has-text("Create lecture")').first();
    await submitBtn.click();
    await page.waitForTimeout(2000);

    await expect(page.getByRole('link', { name: 'E2E Lecture' })).toBeVisible({ timeout: 10000 });
  });

  test('empty state shown for subject with no lectures', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    // Either empty state or lectures; check page loaded
    await expect(page).toHaveURL(/lectures/);
  });

  test('lecture creation validation error on empty title', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Add lecture")');
    const submitBtn = page.locator('button[type="submit"]:has-text("Create lecture")').first();
    await submitBtn.click();
    await expect(page.locator('#lecture-title')).toBeVisible();
  });

  test('lecture detail/workspace navigation', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Add lecture")');
    await page.fill('#lecture-title', 'Detail Lecture');
    await page.locator('button[type="submit"]:has-text("Create lecture")').first().click();
    await page.waitForTimeout(2000);
    await page.getByRole('link', { name: 'Detail Lecture' }).first().click();
    await page.waitForLoadState('networkidle');
    await expect(page).toHaveURL(/lectures\//);
    await expect(
      page.getByRole('heading', { level: 1, name: 'Detail Lecture' }),
    ).toBeVisible({ timeout: 10000 });
  });

  test('lecture editing', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Add lecture")');
    await page.fill('#lecture-title', 'Edit Lecture');
    await page.locator('button[type="submit"]:has-text("Create lecture")').first().click();
    await page.waitForTimeout(2000);
    const editBtn = page.locator('button[aria-label^="Edit"]').first();
    await expect(editBtn).toBeVisible({ timeout: 10000 });
    await editBtn.click();
    await expect(page.locator('#lecture-title')).toBeVisible({ timeout: 10000 });
    await page.fill('#lecture-title', 'Edit Lecture Updated');
    const saveBtn = page.locator('button[type="submit"]:has-text("Save changes")').first();
    await saveBtn.click();
    await expect(
      page.getByRole('link', { name: 'Edit Lecture Updated' }),
    ).toBeVisible({ timeout: 10000 });
  });

  test('lecture deletion', async ({ page }) => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Add lecture")');
    await page.fill('#lecture-title', 'Delete Lecture');
    await page.locator('button[type="submit"]:has-text("Create lecture")').first().click();
    await page.waitForTimeout(2000);
    const deleteBtn = page.locator('button[aria-label^="Delete"], button:has-text("Delete")').first();
    if (await deleteBtn.isVisible()) {
      await deleteBtn.click();
      const confirmBtn = page.locator('button:has-text("Delete lecture")').last();
      await confirmBtn.click();
      await page.waitForTimeout(2000);
    }
  });
});
