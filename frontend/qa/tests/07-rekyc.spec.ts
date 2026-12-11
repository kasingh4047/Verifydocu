import { test, expect } from '@playwright/test';
import { LoginPage } from '../pages/LoginPage';
import { signedIn } from '../support/api';

test.beforeEach(async ({ page }) => { await new LoginPage(page).signIn('qa-admin'); });

test('TC-RKY-001 the due list shows overdue and due-soon customers with matching counts', async ({ page }) => {
  await page.getByRole('link', { name: 'Re-KYC' }).click();
  const rows = page.getByRole('table', { name: 'Customers due for re-KYC' }).locator('tbody tr');
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText(/Synthetic Renewlate.*Overdue · 40 days late/);
  await expect(rows.nth(1)).toContainText(/Synthetic Renewsoon.*Due soon · 20 days left/);
  await page.getByRole('tab', { name: 'Overdue (1)' }).click();
  await expect(rows).toHaveCount(1);
  await expect(page.getByRole('tab', { name: 'Due soon (1)' })).toBeVisible();
});

test('TC-RKY-002 staff start re-KYC once and get a working customer link', async ({ page, browser }) => {
  await page.goto('/bank/re-kyc');
  await page.getByRole('button', { name: 'Start re-KYC for Synthetic Renewlate' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Start re-KYC' }).click();
  const url = await page.getByLabel('Customer link').inputValue();
  expect(url).toContain('/onboard#token=');
  await page.getByRole('button', { name: 'Done' }).click();
  const row = page.getByRole('row', { name: /Synthetic Renewlate/ });
  await expect(row).toContainText('Awaiting documents');
  await expect(row.getByRole('button', { name: /Start re-KYC/ })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'In progress (1)' })).toBeVisible();

  const customer = await (await browser.newContext()).newPage();
  await customer.goto(url);
  await expect(customer).toHaveURL(/\/onboard\/application/);

  const admin = await signedIn('qa-admin');
  const again = await admin.post('/api/customers/c-renew-late/re-kyc');
  expect(again.status()).toBe(409);
});

test('TC-RKY-003 a higher risk level brings the due date forward', async ({ page }) => {
  await page.goto('/bank/customers/c-renew-soon');
  const card = page.getByRole('region', { name: 'Periodic re-KYC' });
  await expect(card).toContainText(/Due soon · 20 days left/);
  await card.getByRole('combobox', { name: 'Risk level' }).click();
  await page.getByRole('option', { name: 'High' }).click();
  await expect(card).toContainText(/Overdue · \d+ days late/);
});
