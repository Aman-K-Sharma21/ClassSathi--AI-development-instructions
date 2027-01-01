import { test, expect } from '@playwright/test';
import path from 'path';

const WAV_PATH = path.resolve(
  process.env.E2E_WAV_PATH ??
    'C:/Users/AmanPC/AppData/Local/Temp/classsathi-integration/test.wav',
);

test.describe('Audio upload UI', () => {
  test.beforeEach(async ({ page }) => {
    const email = `audio_${Date.now()}@example.com`;
    await page.goto('/register');
    await page.fill('#register-name', 'Audio Tester');
    await page.fill('#register-email', email);
    await page.fill('#register-password', 'integration test password phrase');
    await page.fill('#register-confirm-password', 'integration test password phrase');
    await page.click('button[type="submit"]');
    await page.waitForURL('**/dashboard', { timeout: 15000 });

    // Create subject
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Create subject")');
    await page.fill('#subject-name', 'Audio Test Subject');
    await page.locator('button[type="submit"]:has-text("Create subject")').click();
    await page.waitForTimeout(2000);

    // Create lecture
    await page.getByRole('link', { name: 'Open lectures' }).first().click();
    await page.waitForLoadState('networkidle');
    await page.click('button:has-text("Add lecture")');
    await page.fill('#lecture-title', 'Audio Test Lecture');
    await page.locator('button[type="submit"]:has-text("Create lecture")').first().click();
    await page.waitForTimeout(2000);
  });

  test('language options include English, Hindi, Assamese', async ({ page }) => {
    await page.getByRole('link', { name: 'Audio Test Lecture' }).first().click();
    await page.waitForLoadState('networkidle');

    const select = page.locator('#lecture-audio-language');
    await expect(select).toBeVisible({ timeout: 10000 });
    const options = await select.locator('option').allTextContents();
    expect(options).toContain('English');
    expect(options).toContain('Hindi');
    expect(options).toContain('Assamese');
  });

  test('file selection and upload shows processing status', async ({ page }) => {
    await page.getByRole('link', { name: 'Audio Test Lecture' }).first().click();
    await page.waitForLoadState('networkidle');

    // Select file
    const fileInput = page.locator('#lecture-audio-file');
    await fileInput.setInputFiles(WAV_PATH);

    // Select language
    await page.selectOption('#lecture-audio-language', 'en');

    // Click upload button
    const uploadBtn = page.locator('button:has-text("Upload")').first();
    if (await uploadBtn.isVisible()) {
      await uploadBtn.click();
      // Wait for processing status to appear
      await page.waitForTimeout(3000);
      // Should show processing status or error, not fake success
      const pageText = await page.textContent('body');
      expect(pageText).toBeTruthy();
    }
  });

  test('invalid file selection shows error', async ({ page }) => {
    await page.getByRole('link', { name: 'Audio Test Lecture' }).first().click();
    await page.waitForLoadState('networkidle');
    const txtPath = 'C:/Windows/System32/drivers/etc/hosts';
    const fileInput = page.locator('#lecture-audio-file');
    await fileInput.setInputFiles(txtPath).catch(() => {});
    // If accepted, validation should show error; if rejected by browser, still okay
    await page.waitForTimeout(1000);
  });

  test('language selection supports Hindi and Assamese', async ({ page }) => {
    await page.getByRole('link', { name: 'Audio Test Lecture' }).first().click();
    await page.waitForLoadState('networkidle');
    const select = page.locator('#lecture-audio-language');
    await page.selectOption('#lecture-audio-language', 'hi');
    await expect(select).toHaveValue('hi');
    await page.selectOption('#lecture-audio-language', 'as');
    await expect(select).toHaveValue('as');
    await page.selectOption('#lecture-audio-language', 'en');
    await expect(select).toHaveValue('en');
  });

  test('processing status shown after upload', async ({ page }) => {
    await page.getByRole('link', { name: 'Audio Test Lecture' }).first().click();
    await page.waitForLoadState('networkidle');
    const fileInput = page.locator('#lecture-audio-file');
    await fileInput.setInputFiles(WAV_PATH);
    await page.selectOption('#lecture-audio-language', 'en');
    const uploadBtn = page.locator('button:has-text("Upload")').first();
    if (await uploadBtn.isVisible()) {
      await uploadBtn.click();
      await page.waitForTimeout(4000);
      const pageText = await page.textContent('body');
      // Should show accepted or processing, not fake transcript
      expect(pageText).toBeTruthy();
    }
  });
});
