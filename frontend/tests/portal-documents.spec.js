import { test, expect } from '@playwright/test';
import { syntheticPdf, syntheticPng } from './synthetic-files.js';

// Portal document step with a mocked API: progress, transient failure + retry, batch upload, removal.
function application(documents = []) {
  const uploaded = documents.map((item) => item.category);
  return {
    reference: 'KYC-261118-SYNTH1', bank_name: 'Synthetic Bank', status: 'AWAITING_DOCUMENTS', required_documents: ['PAN_CARD', 'PASSPORT', 'ADDRESS_PROOF'],
    due_date: null, masked_mobile: '+91******3210', greeting_name: 'Synthetic', correction_reason: null, can_edit: true,
    details: { full_name: 'Synthetic Person', date_of_birth: '1990-01-01', email: null, address: 'Synthetic Road', consented_at: null, submitted_at: null, version: 1 },
    link_expires_at: '2026-12-01T00:00:00', consent_version: 'kyc-consent-2026-11', max_upload_mb: 10, documents,
    missing_documents: ['PAN_CARD', 'PASSPORT', 'ADDRESS_PROOF'].filter((key) => !uploaded.includes(key)),
  };
}
const documentFor = (category, filename) => ({
  id: `doc-${category}`, category, status: 'UPLOADED', resubmission_note: null, can_replace: true,
  current_version: { id: `v-${category}`, original_filename: filename, content_type: 'application/pdf', size_bytes: 2048, page_count: 1, created_at: '2026-11-18T10:00:00', submitted: false, can_delete: true },
});

test('customer uploads with retry, batch upload, removal and submission gating', async ({ page }) => {
  let documents = [];
  let failNext = true;
  await page.route('**/api/portal/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === '/api/portal/application' || url.pathname === '/api/portal/application/details') return route.fulfill({ json: application(documents) });
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(60, 60) });
    const upload = url.pathname.match(/^\/api\/portal\/documents\/([A-Z_]+)$/);
    if (upload && request.method() === 'POST') {
      expect(request.headers()['x-file-name']).toBeTruthy();
      if (upload[1] === 'PAN_CARD' && failNext) { failNext = false; return route.fulfill({ status: 503, json: { detail: 'The document could not be stored. Please try again.' } }); }
      documents = [...documents.filter((item) => item.category !== upload[1]), documentFor(upload[1], decodeURIComponent(request.headers()['x-file-name']))];
      return route.fulfill({ status: 201, json: application(documents) });
    }
    if (request.method() === 'DELETE') {
      documents = documents.filter((item) => !url.pathname.includes(item.id));
      return route.fulfill({ json: application(documents) });
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });

  await page.goto('/onboard/application');
  await page.getByRole('button', { name: 'Start' }).click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  await expect(page.getByRole('heading', { name: 'Documents' })).toBeVisible();
  await expect(page.getByText('3 still needed')).toBeVisible();

  // A transient server failure offers Retry; the retried upload succeeds.
  await page.getByLabel('Choose file for PAN Card').setInputFiles({ name: 'pan.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('PAN') });
  await expect(page.getByText('The document could not be stored. Please try again.')).toBeVisible();
  await page.getByRole('group', { name: 'PAN Card document' }).getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByRole('group', { name: 'PAN Card document' }).getByText('pan.pdf', { exact: false })).toBeVisible();

  // Oversized files are rejected before upload.
  await page.getByLabel('Choose file for Passport').setInputFiles({ name: 'huge.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(11 * 1024 * 1024) });
  await expect(page.getByText('Files must be 10 MB or smaller.')).toBeVisible();

  // Several files at once, each matched to a document type.
  await page.getByLabel('Choose several files').setInputFiles([
    { name: 'passport.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('Passport') },
    { name: 'utility-bill.png', mimeType: 'image/png', buffer: syntheticPng(400, 300, [10, 120, 90]) },
  ]);
  const comboboxes = page.getByRole('combobox', { name: 'Document' });
  await expect(comboboxes).toHaveCount(2);
  await expect(comboboxes.nth(0)).toHaveText('Passport');  // missing documents are suggested first
  await expect(comboboxes.nth(1)).toHaveText('Address proof');
  await comboboxes.nth(1).click();
  await page.getByRole('option', { name: 'Passport' }).click();
  await expect(page.getByText('Chosen twice').first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Upload all' })).toBeDisabled();
  await comboboxes.nth(1).click();
  await page.getByRole('option', { name: 'Address proof' }).click();
  await page.getByRole('button', { name: 'Upload all' }).click();
  await expect(page.getByRole('group', { name: 'Address proof document' }).getByText('utility-bill.png', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Continue' })).toBeEnabled();

  // Removing an unsubmitted upload makes the document required again.
  await page.getByRole('button', { name: 'Remove Address proof' }).click();
  await expect(page.getByText('1 still needed')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Continue' })).toBeDisabled();
});

test('a document that fails the quality check must be replaced before submission', async ({ page }) => {
  const failed = {
    ...documentFor('PAN_CARD', 'pan-blurry.jpg'),
    current_version: {
      ...documentFor('PAN_CARD', 'pan-blurry.jpg').current_version,
      quality: { status: 'FAILED', checked_at: '2026-11-18T10:00:00', issues: [
        { code: 'BLURRY', severity: 'FAILED', message: 'The document is too blurry to read. Hold the camera steady and upload a new photo.' },
      ] },
    },
  };
  let documents = [failed, documentFor('PASSPORT', 'passport.pdf'), documentFor('ADDRESS_PROOF', 'bill.pdf')];
  const view = () => ({ ...application(documents), missing_documents: documents.some((item) => item.current_version.quality?.status === 'FAILED') ? ['PAN_CARD'] : [],
    quality_failed_documents: documents.filter((item) => item.current_version.quality?.status === 'FAILED').map((item) => item.category) });
  await page.route('**/api/portal/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === '/api/portal/application' || url.pathname === '/api/portal/application/details') return route.fulfill({ json: view() });
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(60, 60) });
    if (url.pathname === '/api/portal/documents/PAN_CARD' && request.method() === 'POST') {
      documents = [documentFor('PAN_CARD', 'pan-clear.pdf'), ...documents.slice(1)];
      return route.fulfill({ status: 201, json: view() });
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });

  await page.goto('/onboard/application');
  await page.getByRole('button', { name: 'Start' }).click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  const pan = page.getByRole('group', { name: 'PAN Card document' });
  await expect(pan.getByText('Needs a clearer copy', { exact: true })).toBeVisible();
  await expect(pan.getByRole('alert')).toContainText('too blurry to read');
  await expect(page.getByText(/One document needs a clearer copy before you can continue: PAN Card/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Continue' })).toBeDisabled();

  await pan.getByLabel('Choose file for PAN Card').setInputFiles({ name: 'pan-clear.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('PAN clear copy') });
  await expect(pan.getByText(/pan-clear\.pdf/)).toBeVisible();
  await expect(pan.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Continue' })).toBeEnabled();
});

test('an Aadhaar card uploaded as the PAN card is identified and must be replaced', async ({ page }) => {
  const wrong = {
    ...documentFor('PAN_CARD', 'aadhaar.jpg'),
    current_version: {
      ...documentFor('PAN_CARD', 'aadhaar.jpg').current_version,
      quality: { status: 'FAILED', checked_at: '2026-11-18T10:00:00', issues: [
        { code: 'WRONG_DOCUMENT_TYPE', severity: 'FAILED', message: 'This is not a PAN card. Please upload your PAN card.', expected_type: 'PAN_CARD', detected_type: 'AADHAAR_CARD' },
      ] },
    },
  };
  let documents = [wrong, documentFor('PASSPORT', 'passport.pdf'), documentFor('ADDRESS_PROOF', 'bill.pdf')];
  let submitAttempts = 0;
  const failedKeys = () => documents.filter((item) => item.current_version.quality?.status === 'FAILED').map((item) => item.category);
  const view = () => ({ ...application(documents), missing_documents: failedKeys(), quality_failed_documents: failedKeys() });
  await page.route('**/api/portal/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === '/api/portal/application' || url.pathname === '/api/portal/application/details') return route.fulfill({ json: view() });
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(60, 60) });
    if (url.pathname === '/api/portal/application/submit') { submitAttempts += 1; return route.fulfill({ status: 409, json: { detail: 'blocked' } }); }
    if (url.pathname === '/api/portal/documents/PAN_CARD' && request.method() === 'POST') {
      documents = [documentFor('PAN_CARD', 'pan.pdf'), ...documents.slice(1)];
      return route.fulfill({ status: 201, json: view() });
    }
    return route.fulfill({ status: 404, json: { detail: 'Not mocked' } });
  });

  await page.goto('/onboard/application');
  await page.getByRole('button', { name: 'Start' }).click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  const pan = page.getByRole('group', { name: 'PAN Card document' });
  await expect(pan.getByText('Wrong document', { exact: true })).toBeVisible();
  await expect(pan.getByRole('alert')).toContainText('This is not a PAN card. Please upload your PAN card.');
  await expect(pan.getByRole('alert')).toContainText('upload the correct document');
  await expect(page.getByText(/The file uploaded for PAN Card is not the right document/)).toBeVisible();
  // The submission path is not reachable while the mismatch remains.
  await expect(page.getByRole('button', { name: 'Continue' })).toBeDisabled();
  expect(submitAttempts).toBe(0);

  await pan.getByLabel('Choose file for PAN Card').setInputFiles({ name: 'pan.pdf', mimeType: 'application/pdf', buffer: syntheticPdf('INCOME TAX DEPARTMENT PAN') });
  await expect(pan.getByText('Wrong document', { exact: true })).toHaveCount(0);
  await expect(pan.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Continue' })).toBeEnabled();
});

test('a confirmed document shows success; an unidentified one asks for a clearer copy, not "wrong document"', async ({ page }) => {
  const withQuality = (category, filename, quality) => ({ ...documentFor(category, filename),
    current_version: { ...documentFor(category, filename).current_version, quality } });
  const documents = [
    withQuality('PAN_CARD', 'pan.png', { status: 'PASSED', checked_at: null, issues: [
      { code: 'TYPE_CONFIRMED', severity: 'INFO', message: 'PAN card detected successfully.', expected_type: 'PAN_CARD', detected_type: 'PAN_CARD', confidence: 0.88 }] }),
    withQuality('PASSPORT', 'passport.png', { status: 'FAILED', checked_at: null, issues: [
      { code: 'TYPE_UNCERTAIN', severity: 'FAILED', message: 'We could not confidently identify this document. Please upload a clearer, complete copy of your passport.', expected_type: 'PASSPORT', detected_type: null, confidence: 0.38 }] }),
    documentFor('ADDRESS_PROOF', 'bill.pdf'),
  ];
  const view = { ...application(documents), missing_documents: ['PASSPORT'], quality_failed_documents: ['PASSPORT'] };
  await page.route('**/api/portal/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(60, 60) });
    return route.fulfill({ json: view });
  });
  await page.goto('/onboard/application');
  await page.getByRole('button', { name: 'Start' }).click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  const pan = page.getByRole('group', { name: 'PAN Card document' });
  await expect(pan.getByText('PAN card detected successfully.')).toBeVisible();
  const passport = page.getByRole('group', { name: 'Passport document' });
  await expect(passport.getByText('Needs a clearer copy', { exact: true })).toBeVisible();
  await expect(passport.getByText('Wrong document', { exact: true })).toHaveCount(0);
  await expect(passport.getByRole('alert')).toContainText('We could not confidently identify this document.');
  await expect(passport.getByRole('alert')).not.toContainText('failed the quality check');
  await expect(page.getByRole('button', { name: 'Continue' })).toBeDisabled();
});

test('a one-sided passport offers "Add last page" and shows both pages once added', async ({ page }) => {
  const passport = (pages, issues) => ({ ...documentFor('PASSPORT', pages === 1 ? 'passport.png' : 'passport (front and last page).pdf'),
    current_version: { ...documentFor('PASSPORT', 'x').current_version, original_filename: pages === 1 ? 'passport.png' : 'passport (front and last page).pdf',
      page_count: pages, quality: { status: issues.some((item) => item.severity === 'WARNING') ? 'WARNING' : 'PASSED', checked_at: null, issues } } });
  const confirmed = { code: 'TYPE_CONFIRMED', severity: 'INFO', message: 'Passport detected successfully.' };
  let documents = [documentFor('PAN_CARD', 'pan.pdf'), passport(1, [confirmed,
    { code: 'ADDRESS_ON_BACK', severity: 'WARNING', message: 'Your address is on the last page of your passport. Choose “Add last page” so your bank can read it.' }]),
    documentFor('ADDRESS_PROOF', 'bill.pdf')];
  let backPosted = false;
  await page.route('**/api/portal/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/preview')) return route.fulfill({ contentType: 'image/png', body: syntheticPng(60, 60) });
    if (url.pathname === '/api/portal/documents/PASSPORT/back' && route.request().method() === 'POST') {
      backPosted = true;
      documents = [documents[0], passport(2, [confirmed]), documents[2]];
    }
    return route.fulfill({ status: route.request().method() === 'POST' ? 201 : 200, json: { ...application(documents), missing_documents: [] } });
  });
  await page.goto('/onboard/application');
  await page.getByRole('button', { name: 'Start' }).click();
  await page.getByRole('button', { name: 'Save and continue' }).click();
  const card = page.getByRole('group', { name: 'Passport document' });
  await expect(card.getByText(/Your address is on the last page of your passport/)).toBeVisible();
  await expect(card.getByRole('alert')).toHaveCount(0);  // a tip, not an error
  await card.getByLabel('Choose last page for Passport').setInputFiles({ name: 'last-page.png', mimeType: 'image/png', buffer: syntheticPng(900, 600) });
  await expect.poll(() => backPosted).toBe(true);
  await expect(card.getByText('Includes the data page and last page.')).toBeVisible();
  await expect(card.getByRole('button', { name: 'Add last page of Passport' })).toHaveCount(0);
  // PAN cards have no second side to add.
  await expect(page.getByRole('group', { name: 'PAN Card document' }).getByRole('button', { name: /Add back side/ })).toHaveCount(0);
});
