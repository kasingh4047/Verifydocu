import { test, expect } from '@playwright/test';

// Automatic reviewer assignment with a mocked API: the bank setting, and availability for reviewers and admins.
const settings = {
  allow_override: true, auto_assign_reviewers: true, mandatory_checks: [], mandatory_check_options: {}, download_role_options: [], export_role_options: [],
  document_download_roles: [], export_roles: [], mask_pii_in_exports: true, name_match_pass: 0.9, name_match_warn: 0.75, expiry_warning_days: 30,
  address_proof_max_age_days: 90, document_retention_days: 1825, kyc_data_retention_days: 1825, audit_retention_days: 2555, incomplete_request_expiry_days: 30,
  sla_urgent_hours: 4, sla_high_hours: 8, sla_normal_hours: 24, sla_low_hours: 72, rekyc_high_years: 2, rekyc_medium_years: 8, rekyc_low_years: 10, rekyc_due_soon_days: 60, version: 1, updated_at: '2026-12-10T09:00:00',
};

async function mock(page, role) {
  const state = { saved: [], available: true, failAvailability: false };
  const users = () => [
    { id: 'r1', username: 'synthetic-reviewer', role: 'BANK_REVIEWER', is_active: true, is_available: state.available, must_change_password: false, open_assignments: 2 },
    { id: 'a1', username: 'synthetic-auditor', role: 'AUDITOR', is_active: true, is_available: true, must_change_password: false, open_assignments: 0 }];
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    const body = route.request().postDataJSON();
    const json = (value) => route.fulfill({ json: value });
    if (path === '/api/auth/me') return json({ id: 'me', username: 'synthetic-user', role, bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, is_available: state.available, permissions: [] });
    if (path === '/api/auth/availability' && state.failAvailability) return route.fulfill({ status: 503, json: { detail: 'Try again shortly' } });
    if (path === '/api/auth/availability' || (path === '/api/users/r1' && method === 'PATCH')) {
      state.available = body.is_available;
      return path === '/api/users/r1' ? json(users()[0]) : route.fulfill({ status: 204 });
    }
    if (path === '/api/users') return json(users());
    if (path === '/api/settings') {
      if (method === 'PUT') { state.saved.push(body); return json({ ...settings, ...body, version: 2 }); }
      return json(settings);
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });
  return state;
}

test('an admin turns automatic assignment off', async ({ page }) => {
  const state = await mock(page, 'BANK_ADMIN');
  await page.goto('/bank/settings');
  const setting = page.getByRole('switch', { name: /Assign new requests automatically/ });
  await expect(setting).toBeChecked();
  await setting.uncheck();
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByText('Settings saved and recorded in the audit log.')).toBeVisible();
  expect(state.saved).toHaveLength(1);
  expect(state.saved[0].auto_assign_reviewers).toBe(false);
});

test('an admin marks a reviewer as away in the users list', async ({ page }) => {
  const state = await mock(page, 'BANK_ADMIN');
  await page.goto('/bank/settings');
  await page.getByRole('tab', { name: 'Users' }).click();
  await page.getByRole('switch', { name: 'synthetic-reviewer is available for new requests' }).click(); // flips once the server has saved it
  await expect(page.getByRole('row', { name: /synthetic-reviewer/ })).toContainText('Away');
  expect(state.available).toBe(false);
  await expect(page.getByRole('row', { name: /synthetic-auditor/ }).getByRole('switch')).toHaveCount(0);
});

test('a reviewer switches between available and away from the profile menu', async ({ page }) => {
  const state = await mock(page, 'BANK_REVIEWER');
  await page.goto('/bank/settings');
  await page.getByRole('button', { name: 'Profile menu' }).click();
  const option = page.getByRole('menuitemcheckbox', { name: 'Available for new requests' });
  await expect(option).toHaveAttribute('aria-checked', 'true');
  await option.click();
  await expect(option).toHaveAttribute('aria-checked', 'false');
  await expect(option).toContainText('You get no new requests automatically.');
  expect(state.available).toBe(false);
  state.failAvailability = true;
  await option.click();
  await expect(page.getByRole('alert').filter({ hasText: 'Try again shortly' })).toBeVisible();
  await expect(option).toHaveAttribute('aria-checked', 'false');
});

test('other roles have no availability switch', async ({ page }) => {
  await mock(page, 'BANK_ADMIN');
  await page.goto('/bank/settings');
  await page.getByRole('button', { name: 'Profile menu' }).click();
  await expect(page.getByRole('menuitem', { name: 'Sign out' })).toBeVisible();
  await expect(page.getByRole('menuitemcheckbox')).toHaveCount(0);
});
