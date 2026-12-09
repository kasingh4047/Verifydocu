import { test, expect } from '@playwright/test';

// Request details with a mocked API: the page refreshes while checks run, and that must not
// discard what the user is choosing in the assignment card.
const record = {
  id: 'KYC-REQ2', reference: 'KYC-261118-SYNTH2', bank_id: 'b1', customer_id: 'c1', customer_name: 'Synthetic Person', customer_reference: 'CUS-SYNTH002',
  created_by: 'u1', created_by_name: 'synthetic-admin', assigned_reviewer_id: null, reviewer_name: null, assigned_executive_id: null,
  executive_name: null, priority: 'NORMAL', due_date: null, required_documents: ['PAN_CARD'], status: 'VERIFICATION_IN_PROGRESS', status_reason: null,
  remarks: null, created_at: '2026-11-18T09:00:00', updated_at: '2026-11-18T09:05:00', status_changed_at: '2026-11-18T09:05:00', version: 4,
  allowed_transitions: ['PENDING_REVIEW', 'CORRECTION_REQUIRED', 'CANCELLED'], checks_failed: 0, checks_flagged: 0,
};

test('choosing a reviewer survives the automatic refresh while checks run, and is saved', async ({ page }) => {
  let detailLoads = 0;
  let assigned = null;
  await page.route('**/api/**', (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body) => route.fulfill({ json: body });
    if (url.pathname === '/api/auth/me') return json({ id: 'u1', username: 'synthetic-admin', role: 'BANK_ADMIN', bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, permissions: [] });
    if (url.pathname === '/api/kyc-requests/KYC-REQ2') { detailLoads += 1; return json(assigned ? { ...record, assigned_reviewer_id: 'r1', reviewer_name: 'synthetic-reviewer', version: 5 } : record); }
    if (url.pathname === '/api/kyc-requests/KYC-REQ2/assign' && request.method() === 'POST') {
      assigned = JSON.parse(request.postData());
      return json({ ...record, assigned_reviewer_id: 'r1', reviewer_name: 'synthetic-reviewer', version: 5 });
    }
    if (url.pathname.endsWith('/history')) return json([]);
    if (url.pathname.endsWith('/applicant')) return json(null);
    if (url.pathname === '/api/kyc-requests/reviewers') return json([{ id: 'r1', username: 'synthetic-reviewer' }]);
    if (url.pathname === '/api/kyc-requests/executives') return json([]);
    if (url.pathname.startsWith('/api/notifications')) return json({ items: [], unread: 0 });
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });

  await page.goto('/bank/requests/KYC-REQ2');
  const card = page.getByRole('region', { name: 'Assignment' });
  await card.getByRole('combobox', { name: 'Assign reviewer' }).click();
  await page.getByRole('option', { name: 'synthetic-reviewer' }).click();
  const save = card.getByRole('button', { name: 'Save assignment' });
  await expect(save).toBeEnabled();

  // Wait for at least one automatic refresh (every 4 s while checks run): the choice must survive.
  const loadsBefore = detailLoads;
  await expect.poll(() => detailLoads, { timeout: 10000 }).toBeGreaterThan(loadsBefore);
  await expect(card.getByRole('combobox', { name: 'Assign reviewer' })).toHaveText('synthetic-reviewer');
  await expect(save).toBeEnabled();

  await save.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm' }).click();
  await expect.poll(() => assigned).toEqual({ reviewer_id: 'r1', version: 4 });
  await expect(card.getByText('synthetic-reviewer', { exact: true }).first()).toBeVisible();
});
