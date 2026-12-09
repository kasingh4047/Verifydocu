import { test, expect } from '@playwright/test';
import { syntheticPng } from './synthetic-files.js';

// Verification workspace with a mocked API: mismatch highlighting, failure reasons, polling, auditor view.
const record = {
  id: 'KYC-REQ1', reference: 'KYC-261118-SYNTH1', bank_id: 'b1', customer_id: 'c1', customer_name: 'Synthetic Person', customer_reference: 'CUS-SYNTH001',
  created_by: 'u1', created_by_name: 'synthetic-admin', assigned_reviewer_id: 'r1', reviewer_name: 'synthetic-reviewer', assigned_executive_id: null,
  executive_name: null, priority: 'HIGH', due_date: null, required_documents: ['PAN_CARD'], status: 'PENDING_REVIEW', status_reason: null,
  remarks: null, created_at: '2026-11-18T09:00:00', updated_at: '2026-11-18T09:05:00', version: 3, allowed_transitions: ['APPROVED', 'REJECTED', 'CORRECTION_REQUIRED'],
};
const result = (id, name, group, status, extra = {}) => ({ id, check_id: id, check_name: name, group, status, confidence: 0.9, mismatch: false, failure_reason: null,
  extracted_value: null, expected_value: null, document_id: 'd1', processed_at: '2026-11-18T09:04:00', details: null, ...extra });

function verification({ state = 'COMPLETED', values = true } = {}) {
  const results = state === 'COMPLETED' ? [
    result('extraction.ocr', 'Text extraction', 'EXTRACTION', 'PASSED', { extracted_value: '42 words via tesseract 5.4' }),
    result('matching.name_declared', 'Name vs customer-declared', 'MATCHING', 'FAILED', {
      mismatch: true, failure_reason: 'The name on the document differs from the reference (41% similarity).',
      extracted_value: values ? 'VIKRAM UNRELATED' : null, expected_value: values ? 'Synthetic Person' : null,
    }),
    result('integrity.alteration', 'Alteration indicators', 'INTEGRITY', 'WARNING', { failure_reason: 'Image metadata names editing software. Indicators are not proof of tampering.' }),
  ] : [];
  return {
    request_id: 'KYC-REQ1', state, values_visible: values, can_rerun: values, counts: state === 'COMPLETED' ? { PASSED: 1, FAILED: 1, WARNING: 1 } : {},
    documents: [{
      document_id: 'd1', category: 'PAN_CARD', document_status: state === 'COMPLETED' ? 'VERIFICATION_FAILED' : 'PROCESSING', version_id: 'v1', version_number: 1,
      job: { id: 'j1', status: state === 'COMPLETED' ? 'COMPLETED' : 'RUNNING', attempts: 1, error: null, triggered_by_type: 'CUSTOMER', created_at: '2026-11-18T09:03:00', started_at: null, finished_at: null },
      extraction: { engine: 'tesseract 5.4', mean_confidence: 0.91, word_count: 42, has_text: true, fields: {} },
      results,
      comparison: values && state === 'COMPLETED' ? [
        { field: 'name', label: 'Name', document_value: 'VIKRAM UNRELATED', document_confidence: 0.86, method: 'label', declared_value: 'Synthetic Person', bank_value: 'Synthetic Person', status: 'FAILED', mismatch: true },
        { field: 'id_number', label: 'ID number', document_value: 'ABCPK1234E', document_confidence: 0.91, method: 'pattern', declared_value: null, bank_value: null, status: 'PASSED', mismatch: false },
      ] : [],
    }],
    request_checks: [result('biometric.face_match', 'Face verification', 'BIOMETRIC', 'NOT_APPLICABLE', { document_id: null, failure_reason: 'Disabled. Biometric processing requires explicit consent.' })],
    history: [{ id: 'j1', status: 'COMPLETED', attempts: 1, error: null, triggered_by_type: 'CUSTOMER', created_at: '2026-11-18T09:03:00', started_at: null, finished_at: '2026-11-18T09:04:00', document_id: 'd1' }],
    face_verification: { enabled: false, reason: 'Disabled' },
  };
}
const documentDetail = (canView) => ({
  id: 'd1', request_id: 'KYC-REQ1', category: 'PAN_CARD', status: 'VERIFICATION_FAILED', version_count: 1, resubmission_note: null, updated_at: '2026-11-18T09:04:00', version: 2,
  can_view: canView, can_download: canView, allowed_decisions: canView ? ['ACCEPTED', 'REJECTED', 'RESUBMISSION_REQUIRED'] : [], can_delete_current: false, request_reference: record.reference,
  current_version: { id: 'v1', version_number: 1, original_filename: 'pan.png', content_type: 'image/png', size_bytes: 2048, page_count: 1, width: 800, height: 500, uploaded_by_type: 'CUSTOMER', uploaded_by_name: 'Customer', created_at: '2026-11-18T09:02:00', submitted_at: '2026-11-18T09:03:00', deleted: false },
  versions: [{ id: 'v1', version_number: 1, original_filename: 'pan.png', content_type: 'image/png', size_bytes: 2048, page_count: 1, width: 800, height: 500, uploaded_by_type: 'CUSTOMER', uploaded_by_name: 'Customer', created_at: '2026-11-18T09:02:00', submitted_at: '2026-11-18T09:03:00', deleted: false }],
  comments: [],
});

async function mock(page, { role = 'BANK_REVIEWER', states = ['COMPLETED'] } = {}) {
  const values = role !== 'AUDITOR';
  let calls = 0;
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url());
    const json = (body) => route.fulfill({ json: body });
    if (url.pathname === '/api/auth/me') return json({ id: 'r1', username: 'synthetic-reviewer', role, bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, permissions: [] });
    if (url.pathname === '/api/kyc-requests/KYC-REQ1') return json(values ? record : { ...record, allowed_transitions: [] });
    if (url.pathname.endsWith('/verification')) { const state = states[Math.min(calls, states.length - 1)]; calls += 1; return json(verification({ state, values })); }
    if (url.pathname === '/api/documents/d1') return json(documentDetail(values));
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(400, 260) });
    if (url.pathname.endsWith('/review')) return json({
      policy: { verification_complete: true, documents_not_accepted: [], mandatory_failures: [{ check_id: 'matching.name_declared', check_name: 'Name vs customer-declared', category: 'PAN_CARD', failure_reason: 'Names differ' }],
        blockers: [], allow_override: true, can_approve: false, can_approve_with_override: true },
      decisions: [], comments: [],
    });
    if (url.pathname === '/api/documents/d1/text') return json({ text: 'INCOME TAX DEPARTMENT\nXXXX XXXX 1234', engine: 'tesseract 5.4', mean_confidence: 0.91 });
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });
}

test('reviewer sees failures with reasons and highlighted mismatches', async ({ page }) => {
  await mock(page);
  await page.goto('/bank/requests/KYC-REQ1/workspace');
  await expect(page.getByRole('heading', { name: 'Verification workspace' })).toBeVisible();
  await expect(page.getByText(/never approve or reject on their own/)).toBeVisible();
  const details = page.getByRole('complementary', { name: 'Verification details' });
  // Reviewers start on the Review tab: approval readiness and decisions.
  await expect(details.getByRole('list', { name: 'Approval requirements' })).toContainText('1 mandatory check failed');
  await expect(details.getByRole('button', { name: 'Approve', exact: true })).toBeDisabled();
  await details.getByRole('button', { name: 'Approve with override' }).click();
  const dialog = page.getByRole('dialog', { name: 'Approve with a documented override?' });
  await dialog.getByRole('button', { name: 'Approve with override' }).click();
  await expect(dialog.getByText('At least 20 characters.')).toBeVisible();
  await dialog.getByRole('button', { name: 'Back' }).click();
  await details.getByRole('tab', { name: 'Checks' }).click();
  const failed = details.getByRole('listitem', { name: 'Name vs customer-declared', exact: true });
  await expect(failed).toContainText('Failed');
  await expect(failed).toContainText('41% similarity');
  await expect(failed).toContainText('VIKRAM UNRELATED');
  await expect(details.getByRole('listitem', { name: 'Alteration indicators', exact: true })).toContainText('not proof of tampering');
  await expect(details.getByRole('listitem', { name: 'Face verification', exact: true })).toContainText('Not applicable');
  await details.getByRole('tab', { name: 'Fields' }).click();
  const table = details.getByRole('table', { name: 'Field comparison' });
  await expect(table.locator('tr[data-mismatch="true"]')).toHaveCount(1);
  await expect(table.locator('tr[data-mismatch="true"]')).toContainText('VIKRAM UNRELATED');
  await details.getByRole('tab', { name: 'Text' }).click();
  await details.getByRole('button', { name: 'Show extracted text' }).click();
  await expect(details.getByLabel('Extracted text')).toContainText('XXXX XXXX 1234');
  await details.getByRole('tab', { name: 'Document' }).click();
  await expect(details.getByRole('button', { name: 'Request resubmission' })).toBeVisible();
});

test('workspace polls while checks run', async ({ page }) => {
  await mock(page, { states: ['RUNNING', 'RUNNING', 'COMPLETED'] });
  await page.goto('/bank/requests/KYC-REQ1/workspace');
  await expect(page.getByText('Checks are running. Results will appear automatically.')).toBeVisible();
  await page.getByRole('complementary', { name: 'Verification details' }).getByRole('tab', { name: 'Checks' }).click();
  await expect(page.getByRole('complementary', { name: 'Verification details' }).getByRole('listitem', { name: 'Name vs customer-declared', exact: true })).toBeVisible({ timeout: 15000 });
});

test('auditor sees outcomes but not extracted personal data or documents', async ({ page }) => {
  await mock(page, { role: 'AUDITOR' });
  await page.goto('/bank/requests/KYC-REQ1/workspace');
  const details = page.getByRole('complementary', { name: 'Verification details' });
  await expect(details.getByRole('listitem', { name: 'Name vs customer-declared', exact: true })).toContainText('Failed');
  await expect(details.getByText('VIKRAM UNRELATED')).toHaveCount(0);
  await expect(page.getByText('Your role cannot view document images.')).toBeVisible();
  await details.getByRole('tab', { name: 'Fields' }).click();
  await expect(details.getByText('Your role cannot view extracted personal data.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Re-run checks' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Approve' })).toHaveCount(0);
});

test('signing in as someone else in another tab is noticed; the reviewer controls go away', async ({ page }) => {
  // Same browser = same session cookie. Start as the assigned reviewer, then the cookie changes to an admin.
  let me = { id: 'r1', username: 'synthetic-reviewer', role: 'BANK_REVIEWER', bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, permissions: [] };
  await mock(page);
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: me }));
  await page.goto('/bank/requests/KYC-REQ1/workspace');
  const details = page.getByRole('complementary', { name: 'Verification details' });
  await expect(details.getByRole('button', { name: 'Reject', exact: true })).toBeVisible();

  me = { id: 'u9', username: 'synthetic-admin', role: 'BANK_ADMIN', bank_id: 'b1', bank_name: 'Synthetic Bank', max_upload_mb: 10, permissions: [] };
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.getByText('synthetic-admin').first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reject', exact: true })).toHaveCount(0);
});
