import { test, expect } from '@playwright/test';

// Review SLA with a mocked API: queue labels and views, and validation of the time limits in settings.
const hoursFromNow = (hours) => new Date(Date.now() + hours * 3_600_000 + 60_000).toISOString().slice(0, 19);
const row = (id, name, sla_status, hours) => ({
  id, reference: `KYC-261210-${id}`, customer_name: name, status: 'PENDING_REVIEW', priority: 'NORMAL', checks_failed: 0, checks_flagged: 0,
  status_changed_at: hoursFromNow(-5), assigned_reviewer_id: 'r1', reviewer_name: 'synthetic-reviewer', version: 1, sla_status, sla_due_at: hoursFromNow(hours),
});
const rows = [row('LATE01', 'Synthetic Late', 'OVERDUE', -3), row('SOON01', 'Synthetic Soon', 'DUE_SOON', 2), row('TIME01', 'Synthetic Early', 'ON_TIME', 20)];
const settings = {
  allow_override: true, auto_assign_reviewers: true, mandatory_checks: [], mandatory_check_options: {}, download_role_options: [], export_role_options: [], document_download_roles: [], export_roles: [],
  mask_pii_in_exports: true, name_match_pass: 0.9, name_match_warn: 0.75, expiry_warning_days: 30, address_proof_max_age_days: 90, document_retention_days: 1825,
  kyc_data_retention_days: 1825, audit_retention_days: 2555, incomplete_request_expiry_days: 30, sla_urgent_hours: 4, sla_high_hours: 8, sla_normal_hours: 24, sla_low_hours: 72, rekyc_high_years: 2, rekyc_medium_years: 8, rekyc_low_years: 10, rekyc_due_soon_days: 60,
  version: 1, updated_at: '2026-12-10T09:00:00',
};

async function mock(page, role) {
  const calls = { queue: [], saved: [] };
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url());
    const json = (body) => route.fulfill({ json: body });
    if (url.pathname === '/api/auth/me') return json({ id: 'r1', username: 'synthetic-user', role, bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, permissions: [] });
    if (url.pathname === '/api/review-queue') {
      calls.queue.push(Object.fromEntries(url.searchParams));
      const items = url.searchParams.get('view') === 'overdue' ? rows.slice(0, 1) : rows;
      return json({ items, total: items.length, page: 1, page_size: 20, counts: { pending_review: 3, overdue: 1, due_soon: 1, mine: 3, all: 3 } });
    }
    if (url.pathname === '/api/kyc-requests/reviewers') return json([{ id: 'r1', username: 'synthetic-reviewer' }]);
    if (url.pathname === '/api/settings') {
      if (route.request().method() === 'PUT') { calls.saved.push(route.request().postDataJSON()); return json({ ...settings, ...route.request().postDataJSON(), version: 2 }); }
      return json(settings);
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });
  return calls;
}

test('the queue labels review deadlines and filters and sorts by them', async ({ page }) => {
  const calls = await mock(page, 'BANK_REVIEWER');
  await page.goto('/bank/queue');
  await expect(page.getByRole('row', { name: /Synthetic Late/ })).toContainText(/Overdue · 2 h late/);
  await expect(page.getByRole('row', { name: /Synthetic Soon/ })).toContainText(/Due soon · 2 h left/);
  await expect(page.getByRole('row', { name: /Synthetic Early/ })).toContainText(/On time · 20 h left/);
  await page.getByRole('combobox', { name: 'Sort by' }).click();
  await page.getByRole('option', { name: 'Review deadline' }).click();
  await expect.poll(() => calls.queue.at(-1).sort).toBe('deadline');
  await page.getByRole('tab', { name: /Overdue/ }).click();
  await expect(page.getByRole('row', { name: /Synthetic Soon/ })).toHaveCount(0);
  await expect(page.getByRole('row', { name: /Synthetic Late/ })).toBeVisible();
});

for (const role of ['BANK_REVIEWER', 'BANK_ADMIN']) {
  test(`the queue fits a laptop screen without scrolling sideways (${role})`, async ({ page }) => {
    await page.setViewportSize({ width: 1340, height: 700 });
    await mock(page, role);
    await page.goto('/bank/queue');
    const review = page.getByRole('link', { name: 'Review KYC-261210-LATE01' });
    await expect(review).toBeVisible();
    await expect(page.getByRole('row', { name: /Synthetic Late/ })).toContainText('Waiting 4 h');
    const fits = await page.getByRole('table').evaluate((table) => table.parentElement.scrollWidth <= table.parentElement.clientWidth);
    expect(fits).toBe(true);
  });
}

test('review time limits are validated before saving', async ({ page }) => {
  const calls = await mock(page, 'BANK_ADMIN');
  await page.goto('/bank/settings');
  const save = page.getByRole('button', { name: 'Save settings' });
  await page.getByLabel('Urgent priority (hours)').fill('12');
  await expect(page.getByText('A higher priority cannot have a longer review time limit than a lower one.')).toBeVisible();
  await expect(save).toBeDisabled();
  await page.getByLabel('Urgent priority (hours)').fill('2');
  await save.click();
  await expect(page.getByText('Settings saved and recorded in the audit log.')).toBeVisible();
  expect(calls.saved[0]).toMatchObject({ sla_urgent_hours: 2, sla_high_hours: 8, sla_normal_hours: 24, sla_low_hours: 72 });
});
