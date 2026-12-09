import { test, expect } from '@playwright/test';

// The application opens on bank sign-in (there is no separate landing page).
test('the root and unknown paths open sign-in with the synthetic-data notice', async ({ page }) => {
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/api/auth/me', (route) => route.fulfill({ status: 401, json: { detail: 'Not signed in' } }));
  await page.goto('/');
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole('heading', { name: 'Bank sign in' })).toBeVisible();
  await expect(page.getByText(/never make the final KYC decision/)).toBeVisible();
  await expect(page.getByText(/use synthetic data only/)).toBeVisible();
  await expect(page.getByText(/can’t be reached/)).toHaveCount(0);
  await page.goto('/no-such-page');
  await expect(page).toHaveURL(/\/login$/);
});

test('sign-in warns when the API is unavailable', async ({ page }) => {
  await page.route('**/api/health', (route) => route.abort());
  await page.route('**/api/auth/me', (route) => route.abort());
  await page.goto('/login');
  await expect(page.getByRole('alert')).toContainText('DocuVerify can’t be reached right now');
});

test('a signed-in user opening sign-in goes straight to the workspace', async ({ page }) => {
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'u1', username: 'synthetic.admin', role: 'BANK_ADMIN', bank_id: 'b1', bank_name: 'Synthetic Bank', must_change_password: false,
  } }));
  await page.route('**/api/dashboard/**', (route) => route.fulfill({ status: 404, json: { detail: 'Not mocked' } }));
  await page.goto('/');
  await expect(page).toHaveURL(/\/bank$/);
});
