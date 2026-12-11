import { test, expect } from '@playwright/test';

// Periodic re-KYC with a mocked API: what staff see when something goes wrong, and settings validation.
const row = { id: 'c1', reference: 'CUS-TEST0001', full_name: 'Synthetic Renewal', risk_level: 'HIGH', last_kyc_at: '2024-12-01T09:00:00', next_kyc_due: '2026-12-01', rekyc_status: 'OVERDUE', open_request: null };
const request = { id: 'k1', reference: 'KYC-261211-TEST01', status: 'INITIATED', version: 1 };
const settings = {
  allow_override: true, auto_assign_reviewers: true, mandatory_checks: [], mandatory_check_options: {}, download_role_options: [], export_role_options: [],
  document_download_roles: [], export_roles: [], mask_pii_in_exports: true, name_match_pass: 0.9, name_match_warn: 0.75, expiry_warning_days: 30,
  address_proof_max_age_days: 90, document_retention_days: 1825, kyc_data_retention_days: 1825, audit_retention_days: 2555, incomplete_request_expiry_days: 30,
  sla_urgent_hours: 4, sla_high_hours: 8, sla_normal_hours: 24, sla_low_hours: 72, rekyc_high_years: 2, rekyc_medium_years: 8, rekyc_low_years: 10, rekyc_due_soon_days: 60,
  version: 1, updated_at: '2026-12-11T09:00:00',
};

async function mock(page, { role = 'BANK_ADMIN', start = { status: 201, json: request }, link = { status: 500, json: { detail: 'Link service problem' } } } = {}) {
  const state = { saved: [] };
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/auth/me') return route.fulfill({ json: { id: 'me', username: 'synthetic-user', role, bank_id: 'b1', bank_name: 'Synthetic Bank', permissions: [] } });
    if (path === '/api/re-kyc') return route.fulfill({ json: { items: [row], total: 1, page: 1, page_size: 20, counts: { all: 1, overdue: 1, due_soon: 0, in_progress: 0 }, due_soon_days: 60 } });
    if (path === '/api/customers/c1/re-kyc') return route.fulfill(start);
    if (path === '/api/kyc-requests/k1/onboarding-link') return route.fulfill(link);
    if (path === '/api/settings') {
      if (route.request().method() === 'PUT') state.saved.push(route.request().postDataJSON());
      return route.fulfill({ json: settings });
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });
  return state;
}

async function start(page) {
  await page.goto('/bank/re-kyc');
  await page.getByRole('button', { name: 'Start re-KYC for Synthetic Renewal' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Start re-KYC' }).click();
}

test('staff are told when the request exists but its link could not be made', async ({ page }) => {
  await mock(page);
  await start(page);
  const dialog = page.getByRole('dialog', { name: 'Re-KYC started' });
  await expect(dialog).toContainText('Request KYC-261211-TEST01 is created, but the customer link was not: Link service problem');
  await expect(dialog.getByRole('link', { name: 'Open request' })).toHaveAttribute('href', '/bank/requests/k1');
});

test('a refused start shows the reason', async ({ page }) => {
  await mock(page, { start: { status: 409, json: { detail: 'This customer already has an open KYC request (KYC-1)' } } });
  await start(page);
  await expect(page.getByRole('dialog', { name: 'Re-KYC was not started' })).toContainText('already has an open KYC request');
});

test('re-KYC periods are validated before saving', async ({ page }) => {
  const state = await mock(page);
  await page.goto('/bank/settings');
  const save = page.getByRole('button', { name: 'Save settings' });
  await page.getByLabel('High risk (years)').fill('9');
  await expect(page.getByText('A higher-risk customer cannot have a longer re-KYC period than a lower-risk one.')).toBeVisible();
  await expect(save).toBeDisabled();
  await page.getByLabel('High risk (years)').fill('1');
  await save.click();
  await expect(page.getByText('Settings saved and recorded in the audit log.')).toBeVisible();
  expect(state.saved[0]).toMatchObject({ rekyc_high_years: 1, rekyc_medium_years: 8, rekyc_low_years: 10, rekyc_due_soon_days: 60 });
});

test('reviewers have no re-KYC page', async ({ page }) => {
  await mock(page, { role: 'BANK_REVIEWER' });
  await page.goto('/bank/re-kyc');
  await expect(page.getByText('Only bank administrators and KYC executives can manage re-KYC.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Re-KYC' })).toHaveCount(0);
});
