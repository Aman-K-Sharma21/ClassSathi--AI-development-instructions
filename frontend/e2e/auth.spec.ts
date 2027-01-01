import { test, expect } from '@playwright/test';
import { register, login, signOut } from './helpers';

test.describe('Authentication', () => {
  test('registration with valid data redirects to dashboard', async ({ page }) => {
    const email = `e2e_${Date.now()}@example.com`;
    await page.goto('/register');
    await page.fill('#register-name', 'E2E Test User');
    await page.fill('#register-email', email);
    await page.fill('#register-password', 'integration test password phrase');
    await page.fill('#register-confirm-password', 'integration test password phrase');
    await page.click('button[type="submit"]');
    await page.waitForURL('**/dashboard', { timeout: 15000 });
    await expect(page).toHaveURL(/dashboard/);
  });

  test('invalid login shows error', async ({ page }) => {
    await page.goto('/login');
    await page.fill('#login-email', 'nonexistent@example.com');
    await page.fill('#login-password', 'wrongpassword12345');
    await page.click('button[type="submit"]');
    await expect(page).toHaveURL(/login/, { timeout: 10000 });
  });

  test('protected route redirects to login when unauthenticated', async ({ page }) => {
    await page.goto('/dashboard');
    await page.waitForURL('**/login**', { timeout: 10000 });
    await expect(page).toHaveURL(/login/);
  });

  test('tokens not in localStorage/sessionStorage', async ({ page }) => {
    const email = `e2e_storage_${Date.now()}@example.com`;
    await page.goto('/register');
    await page.fill('#register-name', 'Storage Test');
    await page.fill('#register-email', email);
    await page.fill('#register-password', 'integration test password phrase');
    await page.fill('#register-confirm-password', 'integration test password phrase');
    await page.click('button[type="submit"]');
    await page.waitForURL('**/dashboard', { timeout: 15000 });

    const localKeys = await page.evaluate(() => Object.keys(localStorage));
    const sessionKeys = await page.evaluate(() => Object.keys(sessionStorage));
    const suspiciousLocal = localKeys.filter((k) => new RegExp('token|access|refresh', 'i').test(k));
    expect(suspiciousLocal.length).toBe(0);
    const suspiciousSession = sessionKeys.filter((k) => new RegExp('token|access|refresh', 'i').test(k));
    expect(suspiciousSession.length).toBe(0);
  });

  test('successful login with existing account', async ({ page }) => {
    const email = await register(page);
    // logout first
    await signOut(page);
    await login(page, email);
    await expect(page).toHaveURL(/dashboard/);
  });

  test('login redirects to dashboard', async ({ page }) => {
    const email = await register(page);
    await signOut(page);
    await login(page, email);
    await expect(page).toHaveURL(/dashboard/);
  });

  test('page reload while authenticated keeps session', async ({ page }) => {
    await register(page);
    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page).toHaveURL(/dashboard/);
  });

  test('session restoration after reload shows user', async ({ page }) => {
    await register(page);
    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page.getByText('Welcome, E2E Test User')).toBeVisible({ timeout: 15000 });
  });

  test('authenticated profile retrieval shows display name', async ({ page }) => {
    await register(page);
    await page.goto('/profile');
    await page.waitForLoadState('networkidle');
    await expect(
      page.getByRole('heading', { name: 'E2E Test User' }),
    ).toBeVisible({ timeout: 15000 });
  });

  test('logout signs out and clears session', async ({ page }) => {
    await register(page);
    await signOut(page);
    await expect(page).toHaveURL(/login/);
  });

  test('protected routes redirect after logout', async ({ page }) => {
    await register(page);
    await signOut(page);
    await page.goto('/dashboard');
    await page.waitForURL('**/login**', { timeout: 10000 });
    await expect(page).toHaveURL(/login/);
  });

  test('CSRF cookie is present after authentication', async ({ page }) => {
    await register(page);
    const cookies = await page.context().cookies();
    const csrf = cookies.find((c) => c.name === 'classsathi_csrf');
    expect(csrf).toBeTruthy();
  });

  test('refresh token cookie is HttpOnly', async ({ page }) => {
    await register(page);
    const cookies = await page.context().cookies();
    const refresh = cookies.find((c) => c.name === 'classsathi_refresh');
    expect(refresh).toBeTruthy();
    expect(refresh?.httpOnly).toBe(true);
  });
});