import { Page } from '@playwright/test';

export const TEST_PASSWORD = 'integration test password phrase';

export async function register(page: Page, email?: string): Promise<string> {
  const resolvedEmail = email ?? `e2e_${Date.now()}_${Math.random().toString(36).slice(2)}@example.com`;
  await page.goto('/register');
  await page.fill('#register-name', 'E2E Test User');
  await page.fill('#register-email', resolvedEmail);
  await page.fill('#register-password', TEST_PASSWORD);
  await page.fill('#register-confirm-password', TEST_PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL('**/dashboard', { timeout: 15000 });
  return resolvedEmail;
}

export async function login(page: Page, email: string, password: string = TEST_PASSWORD): Promise<void> {
  await page.goto('/login');
  await page.fill('#login-email', email);
  await page.fill('#login-password', password);
  await page.click('button[type="submit"]');
  await page.waitForURL('**/dashboard', { timeout: 15000 });
}

export async function signOut(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Account menu' }).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
  await page.waitForURL('**/login**', { timeout: 15000 });
}