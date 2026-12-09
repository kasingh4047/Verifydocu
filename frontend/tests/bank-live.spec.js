import { spawn } from 'node:child_process';
import { mkdtemp, rm, rmdir } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { test, expect } from '@playwright/test';
import { syntheticBlurryPng, syntheticPdf } from './synthetic-files.js';

let server;
let directory;

test.beforeAll(async () => {
  directory = await mkdtemp(path.join(os.tmpdir(), 'docuverify-browser-'));
  const database = path.join(directory, 'synthetic.db');
  const python = process.env.DOCUVERIFY_TEST_PYTHON || path.resolve('..', '.venv', process.platform === 'win32' ? 'Scripts' : 'bin', process.platform === 'win32' ? 'python.exe' : 'python');
  server = spawn(python, [path.resolve('tests', 'live_server.py'), database], { stdio: ['ignore', 'pipe', 'pipe'] });
  // The API writes JSON request logs to stdout; drain it so a full pipe never blocks the server.
  server.stdout.resume();
  await new Promise((resolve, reject) => {
    let output = '';
    const timer = setTimeout(() => reject(new Error(`Live test server did not start: ${output}`)), 60000);
    server.stderr.on('data', (chunk) => {
      output += chunk.toString();
      if (output.includes('Uvicorn running on')) { clearTimeout(timer); resolve(); }
    });
    server.on('error', (error) => { clearTimeout(timer); reject(error); });
    server.on('exit', (code) => { clearTimeout(timer); reject(new Error(`Live test server exited (${code}): ${output}`)); });
  });
});

test.afterAll(async () => {
  if (server && server.exitCode === null) {
    await new Promise((resolve) => { server.once('exit', resolve); server.kill(); });
  }
  if (directory) {
    for (const name of ['synthetic.db', 'synthetic.db-journal', 'synthetic.db-wal', 'synthetic.db-shm']) {
      for (let attempt = 0; ; attempt += 1) {
        try {
          await rm(path.join(directory, name), { force: true });
          break;
        } catch (error) {
          if (error.code !== 'EBUSY' || attempt >= 20) throw error;
          await new Promise((resolve) => setTimeout(resolve, 250));
        }
      }
    }
    await rm(path.join(directory, 'storage'), { recursive: true, force: true });
    await rmdir(directory);
  }
});

test('bank user manages a real customer and request through the API', async ({ page }) => {
  test.setTimeout(90000);
  await page.goto('/login');
  await page.getByLabel('Username').fill('test-admin');
  await page.getByLabel('Password').fill('synthetic-browser-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  await expect(page.getByText('Total KYC Requests')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Status distribution' })).toBeVisible();
  await page.getByRole('link', { name: 'Customers' }).click();
  await page.getByRole('link', { name: 'Create customer' }).first().click();
  await page.getByLabel('Full name').fill('Synthetic Browser Person');
  await page.getByLabel('Mobile number').fill('1234');
  await page.getByRole('button', { name: 'Save customer' }).click();
  await expect(page.getByText('Enter an Indian 10-digit mobile number, optionally prefixed with +91.')).toBeVisible();
  await page.getByLabel('Mobile number').fill('9876543210');
  await page.getByLabel('Email (optional)').fill('synthetic@example.com');
  await page.getByRole('button', { name: 'Save customer' }).click();
  await expect(page.getByRole('heading', { name: 'Synthetic Browser Person' })).toBeVisible();
  await expect(page.getByText('+919876543210')).toBeVisible();
  await page.getByRole('button', { name: 'Edit customer' }).click();
  await page.getByLabel('Address (optional)').fill('Synthetic address');
  await page.getByRole('button', { name: 'Save customer' }).click();
  await expect(page.getByText('Synthetic address')).toBeVisible();
  await page.getByRole('link', { name: 'Customers' }).click();
  await page.getByRole('button', { name: 'Actions for Synthetic Browser Person' }).click();
  await page.getByRole('menuitem', { name: 'Edit customer' }).click();
  await expect(page.getByLabel('Address (optional)')).toHaveValue('Synthetic address');
  await page.getByRole('button', { name: 'Cancel', exact: true }).click();
  await page.getByRole('link', { name: 'Customers' }).click();
  await page.getByRole('link', { name: 'Create customer' }).click();
  await page.getByLabel('Full name').fill('Synthetic Browser Person');
  await page.getByLabel('Mobile number').fill('9876543211');
  await page.getByLabel('Email (optional)').fill('synthetic@example.com');
  await page.getByRole('button', { name: 'Save customer' }).click();
  await expect(page.getByRole('dialog', { name: 'Review possible duplicates' })).toBeVisible();
  await page.getByRole('dialog').getByRole('button', { name: 'Save anyway' }).click();
  await expect(page.getByText('+919876543211')).toBeVisible();
  await page.getByRole('link', { name: 'KYC requests' }).click();
  await page.getByRole('link', { name: 'Create request' }).first().click();
  await page.getByRole('combobox', { name: /Customer/ }).fill('Synthetic Browser');
  await page.getByRole('option', { name: /Synthetic Browser Person.*9876543210/ }).click();
  await page.getByLabel('PAN Card').check();
  await page.getByRole('button', { name: 'Create request' }).click();
  await expect(page.getByRole('heading', { name: 'KYC request', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Request information' }).getByText('PAN Card', { exact: false })).toBeVisible();
  await page.getByLabel('Assign reviewer').click();
  await page.getByRole('option', { name: 'test-reviewer' }).click();
  await page.getByRole('button', { name: 'Save assignment' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm' }).click();
  await expect(page.getByText('Reviewer assigned: test-reviewer')).toBeVisible();
  const requestUrl = page.url();
  await page.getByRole('link', { name: 'KYC requests' }).click();
  const awaitingCard = page.getByText('Awaiting customer', { exact: true }).locator('..').locator('..');
  await expect(awaitingCard).toContainText('0');
  await expect(page.getByRole('cell', { name: 'PAN Card' })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'test-reviewer' })).toBeVisible();
  await page.getByLabel('Customer name or request ID').fill('No such synthetic customer');
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await expect(page.getByText('No matching requests')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(page.getByRole('cell', { name: 'PAN Card' })).toBeVisible();
  await page.getByLabel('From date').fill('2000-01-01');
  await page.getByLabel('To date').fill('2000-01-02');
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await expect(page.getByText('No matching requests')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  const failingRequest = '**/api/kyc-requests?*';
  await page.route(failingRequest, (route) => route.abort());
  await page.getByLabel('Customer name or request ID').fill('retry check');
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Retry' })).toBeVisible();
  await page.unroute(failingRequest);
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('No matching requests')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.getByLabel('Username').fill('test-reviewer');
  await page.getByLabel('Password').fill('synthetic-browser-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  await expect(page.getByText('Synthetic Browser Person')).toBeVisible();
  await page.goto(requestUrl);
  await expect(page.getByText('Reviewer assigned: test-reviewer')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cancel request' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.getByLabel('Username').fill('test-admin');
  await page.getByLabel('Password').fill('synthetic-browser-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  await page.goto(requestUrl);
  await page.getByRole('button', { name: 'Mark awaiting documents' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm' }).click();
  await expect(page.getByText('Awaiting documents', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Dashboard' }).click();
  await page.getByRole('link', { name: 'View Awaiting customer requests' }).click();
  await expect(page.getByRole('heading', { name: 'KYC Requests', level: 1 })).toBeVisible();
  await expect(page.getByText('Awaiting customer', { exact: true }).locator('..').locator('..')).toContainText('1');
  await expect(page.getByRole('combobox', { name: 'Status' })).toHaveText('Awaiting documents');
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByRole('combobox', { name: 'Status' }).click();
  await page.getByRole('option', { name: 'Awaiting documents' }).click();
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'PAN Card' })).toBeVisible();
  await page.goto(requestUrl);
  await page.getByRole('button', { name: 'Cancel request' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm' }).click();
  await expect(page.getByText('Cancelled', { exact: true })).toBeVisible();
  await expect(page.getByText('Request cancelled')).toBeVisible();
  await page.getByRole('link', { name: 'Dashboard' }).click();
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  await expect(page.getByText('Synthetic Browser Person')).toBeVisible();
  await page.getByRole('button', { name: 'Collapse sidebar' }).click();
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible();
  await page.getByRole('button', { name: 'Expand sidebar' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Open navigation' }).click();
  await expect(page.getByRole('button', { name: 'Close navigation' })).toBeVisible();
  await page.getByRole('link', { name: 'KYC requests' }).click();
  await expect(page.getByRole('heading', { name: 'KYC Requests', level: 1 })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  expect((await page.getByLabel('Customer name or request ID').boundingBox()).height).toBeLessThan(80);
  await page.getByRole('button', { name: 'Profile menu' }).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Bank sign in' })).toBeVisible();
});

async function signIn(page, username) {
  await page.goto('/login');
  await page.getByLabel('Username').fill(username);
  await page.getByLabel('Password').fill('synthetic-browser-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
}

async function signOut(page) {
  await page.getByRole('button', { name: 'Profile menu' }).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Bank sign in' })).toBeVisible();
}

async function confirmTransition(page, button, reason) {
  await page.getByRole('button', { name: button, exact: true }).click();
  const dialog = page.getByRole('dialog');
  if (reason !== undefined) {
    await dialog.getByRole('button', { name: 'Confirm' }).click();
    await expect(dialog.getByText('A reason is required.')).toBeVisible();
    await dialog.getByRole('textbox').fill(reason);
  }
  await dialog.getByRole('button', { name: 'Confirm' }).click();
  await expect(dialog).toBeHidden();
}

async function generateLink(page) {
  await page.getByRole('button', { name: /Generate (onboarding|new) link/ }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Generate link' }).click();
  const link = await page.getByRole('textbox', { name: 'Onboarding link' }).inputValue();
  expect(link).toMatch(/\/onboard#token=[\w-]{40,}$/);
  return link;
}

async function completePortal(portal, link, { name = 'Synthetic Journey Person', resume = false } = {}) {
  await portal.goto(link);
  await expect(portal).toHaveURL(/\/onboard\/application$/);
  expect(portal.url()).not.toContain('token');
  if (!resume) {
    await expect(portal.getByRole('heading', { name: /Hello, Synthetic/ })).toBeVisible();
    await portal.getByRole('button', { name: 'Start' }).click();
  }
  await portal.getByLabel('Full name').fill('');
  await portal.getByRole('button', { name: 'Save and continue' }).click();
  await expect(portal.getByText('Enter your full name.')).toBeVisible();
  await portal.getByLabel('Full name').fill(name);
  await portal.getByLabel('Date of birth').fill('1991-04-12');
  await portal.getByLabel('Residential address').fill('7 Synthetic Lane, Pune');
  await portal.getByRole('button', { name: 'Save and continue' }).click();
  await expect(portal.getByRole('heading', { name: 'Documents' })).toBeVisible();
  if (!resume) {
    const continueButton = portal.getByRole('button', { name: 'Continue' });
    await expect(continueButton).toBeDisabled();
    await portal.getByLabel('Choose file for Passport').setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('not a document') });
    await expect(portal.getByText('Upload a PDF, JPG or PNG file.')).toBeVisible();
    const passportCard = portal.getByRole('group', { name: 'Passport document' });
    // The wrong document (a PAN card uploaded as the passport) is identified from its text on upload.
    await portal.getByLabel('Choose file for Passport').setInputFiles({ name: 'pan.pdf', mimeType: 'application/pdf',
      buffer: syntheticPdf(['INCOME TAX DEPARTMENT', 'Permanent Account Number', 'ABCPK1234E', 'Name: Synthetic Journey Person']) });
    await expect(passportCard.getByText('Wrong document', { exact: true })).toBeVisible();
    await expect(passportCard.getByRole('alert')).toContainText('This appears to be a PAN card, not a passport. Please upload your passport.');
    await expect(portal.getByText(/The file uploaded for Passport is not the right document/)).toBeVisible();
    await expect(continueButton).toBeDisabled();
    // A blurry photo is checked on upload too: the customer sees why, and cannot continue until it is replaced.
    await portal.getByLabel('Choose file for Passport').setInputFiles({ name: 'passport-photo.png', mimeType: 'image/png', buffer: syntheticBlurryPng() });
    await expect(passportCard.getByText('Needs a clearer copy', { exact: true })).toBeVisible();
    await expect(passportCard.getByRole('alert')).toContainText('failed the quality check');
    await expect(passportCard.getByRole('alert')).toContainText('too blurry to read');
    await expect(portal.getByText(/One document needs a clearer copy before you can continue: Passport/)).toBeVisible();
    await expect(continueButton).toBeDisabled();
    // The replacement is checked again; a readable copy clears the block.
    await portal.getByLabel('Choose file for Passport').setInputFiles({ name: 'passport.pdf', mimeType: 'application/pdf',
      buffer: syntheticPdf(['Synthetic passport specimen for automated browser tests', 'Name: Synthetic Journey Person', 'Date of birth: 12/04/1991']) });
    await expect(portal.getByText(/passport\.pdf/)).toBeVisible();
    await expect(passportCard.getByText('Passport detected successfully.')).toBeVisible();
    await expect(passportCard.getByRole('alert')).toHaveCount(0);
    await expect(portal.getByText(/needs a clearer copy before you can continue/)).toHaveCount(0);
    await expect(portal.getByRole('group', { name: 'Passport document' }).getByText('Uploaded', { exact: true })).toBeVisible();
    await expect(portal.getByRole('img', { name: 'Preview of Passport' })).toBeVisible();
  }
  await portal.getByRole('button', { name: 'Continue' }).click();
  await expect(portal.getByText(name, { exact: true })).toBeVisible();
  const submit = portal.getByRole('button', { name: 'Submit application' });
  await expect(submit).toBeDisabled();
  await portal.getByRole('checkbox').check();
  await submit.click();
  await expect(portal.getByText(/Your application has been submitted/)).toBeVisible();
}

test('KYC journey: inline customer, onboarding link, portal submission, correction, review and approval', async ({ page, browser }) => {
  test.setTimeout(150000);
  await signIn(page, 'test-executive');
  await page.getByRole('link', { name: 'KYC requests' }).click();
  await page.getByRole('link', { name: 'Create request' }).first().click();
  await page.getByRole('button', { name: 'New customer' }).click();
  await page.getByLabel('Full name').fill('Synthetic Journey Person');
  await page.getByLabel('Mobile number').fill('12345');
  await page.getByLabel('Passport').check();
  await page.getByRole('button', { name: 'Create request' }).click();
  await expect(page.getByText('Enter an Indian 10-digit mobile number, optionally prefixed with +91.')).toBeVisible();
  await page.getByLabel('Mobile number').fill('9123456780');
  await page.getByRole('combobox', { name: 'Priority' }).click();
  await page.getByRole('option', { name: 'Urgent' }).click();
  await page.getByRole('combobox', { name: 'Reviewer' }).click();
  await page.getByRole('option', { name: 'test-reviewer' }).click();
  await page.getByRole('button', { name: 'Create request' }).click();

  await expect(page.getByRole('heading', { name: 'KYC request', exact: true })).toBeVisible();
  const reference = (await page.locator('.MuiTypography-overline').first().textContent()).trim();
  expect(reference).toMatch(/^KYC-\d{6}-[0-9A-Z]{6}$/);
  await expect(page.getByText('Urgent', { exact: true })).toBeVisible();
  await expect(page.getByText('Initiated', { exact: true })).toBeVisible();
  const requestUrl = page.url();

  const link = await generateLink(page);
  await expect(page.getByText('Awaiting documents', { exact: true })).toBeVisible();
  await expect(page.getByText('Onboarding link issued')).toBeVisible();

  const customer = await browser.newContext();
  const portal = await customer.newPage();
  await completePortal(portal, link);
  // The portal cookie must not grant access to the bank workspace.
  await portal.goto('/bank');
  await expect(portal.getByText('Session expired or not signed in.')).toBeVisible();

  await page.goto(requestUrl);
  // Automated checks run in the background and route the request to the assigned reviewer.
  await expect(page.getByText('Pending review', { exact: true }).first()).toBeVisible({ timeout: 45000 });
  await expect(page.getByText('7 Synthetic Lane, Pune')).toBeVisible();
  await expect(page.getByText('Customer consent recorded')).toBeVisible();
  await expect(page.getByText('Automated verification completed')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Approve' })).toHaveCount(0);

  await signOut(page);
  await signIn(page, 'test-reviewer');
  await expect(page.getByRole('link', { name: 'Customers' })).toHaveCount(0);
  // The reviewer is notified that the application is ready; the notification opens the workspace.
  await page.getByRole('button', { name: /Notifications, \d+ unread/ }).click();
  await page.getByRole('button', { name: new RegExp(`Review pending: Automated checks finished for ${reference}`) }).click();
  await expect(page.getByRole('heading', { name: 'Verification workspace' })).toBeVisible();
  await page.goto(requestUrl);
  // Verification workspace: document beside the automated results.
  await page.getByRole('link', { name: 'Open verification workspace' }).click();
  await expect(page.getByRole('heading', { name: 'Verification workspace' })).toBeVisible();
  const details = page.getByRole('complementary', { name: 'Verification details' });
  // Review tab: approval is blocked until the document is accepted.
  await expect(details.getByRole('list', { name: 'Approval requirements' })).toContainText('Accept every document');
  await expect(details.getByRole('button', { name: 'Approve', exact: true })).toBeDisabled();
  await details.getByRole('tab', { name: 'Checks' }).click();
  await expect(details.getByRole('listitem', { name: 'Text extraction', exact: true })).toBeVisible();
  await expect(details.getByRole('listitem', { name: 'Alteration indicators', exact: true })).toContainText(/Passed|Warning/);
  // Version 1 was the wrong document and version 2 the blurry photo, each deleted when replaced; version 3 was submitted.
  await expect(page.getByRole('img', { name: 'Page 1 of version 3' })).toBeVisible();
  await details.getByRole('tab', { name: 'Fields' }).click();
  await expect(details.getByRole('table', { name: 'Field comparison' })).toBeVisible();
  await details.getByRole('tab', { name: 'Text' }).click();
  await details.getByRole('button', { name: 'Show extracted text' }).click();
  await expect(details.getByLabel('Extracted text')).toContainText(/synthetic passport/i);
  await page.getByRole('link', { name: 'Back to request' }).click();
  // Review the document in the in-page viewer without leaving the request.
  await page.getByRole('group', { name: 'Passport document' }).getByRole('button', { name: 'Open' }).click();
  const viewer = page.getByRole('dialog', { name: 'Passport' });
  await expect(viewer.getByRole('img', { name: 'Page 1 of version 3' })).toBeVisible();
  await expect(viewer.getByText('100%')).toBeVisible();
  await viewer.getByRole('button', { name: 'Zoom in' }).click();
  await expect(viewer.getByText('125%')).toBeVisible();
  await viewer.getByRole('button', { name: 'Rotate' }).click();
  await expect(viewer.getByText('passport.pdf')).toBeVisible();
  await expect(viewer.getByRole('link', { name: 'Download' })).toBeVisible();
  await viewer.getByRole('button', { name: 'Accept' }).click();
  await viewer.getByRole('button', { name: 'Confirm: Accepted' }).click();
  await expect(viewer.getByText('Accepted', { exact: true }).first()).toBeVisible();
  await viewer.getByRole('button', { name: 'Close viewer' }).click();
  await expect(page.getByText('Passport uploaded (version 1): wrong document type, customer asked to replace it')).toBeVisible();
  await expect(page.getByText('Passport uploaded (version 2): failed the quality check, customer asked to replace it')).toBeVisible();
  await expect(page.getByText('Unusable upload removed after the customer replaced it (version 1)')).toBeVisible();
  await expect(page.getByText('Unusable upload removed after the customer replaced it (version 2)')).toBeVisible();
  await expect(page.getByText('Passport uploaded (version 3)', { exact: true })).toBeVisible();
  await confirmTransition(page, 'Request correction', 'Please enter your full name as printed on your passport.');
  await expect(page.getByText('Correction required', { exact: true })).toBeVisible();

  await portal.goto(link);
  await expect(portal.getByText('Please enter your full name as printed on your passport.')).toBeVisible();
  await expect(portal.getByText('Correction needed')).toBeVisible();
  await completePortal(portal, link, { name: 'Synthetic Journey Person Corrected', resume: true });

  await page.goto(requestUrl);
  // Resubmission re-runs every check (corrected details change the matching results).
  await expect(page.getByText('Pending review', { exact: true }).first()).toBeVisible({ timeout: 45000 });
  await confirmTransition(page, 'Approve');
  await expect(page.getByText('Approved', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reject' })).toHaveCount(0);

  await page.getByRole('link', { name: 'Dashboard' }).click();
  const metrics = page.getByRole('region', { name: 'Key metrics' });
  await expect(metrics.getByText('Approved', { exact: true }).locator('..').locator('..')).toContainText('1');

  await portal.reload();
  await expect(portal.getByText(/Your KYC has been approved/)).toBeVisible();

  // Customer history, prefilled request creation, and a revoked link that stops working.
  await signOut(page);
  await signIn(page, 'test-admin');
  await page.getByRole('link', { name: 'Customers' }).click();
  await page.getByLabel('Search customers').fill('Synthetic Journey');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await page.getByRole('link', { name: 'Synthetic Journey Person' }).click();
  await expect(page.getByText(reference)).toBeVisible();
  await page.getByRole('link', { name: 'New KYC request' }).click();
  await expect(page.getByRole('combobox', { name: 'Customer' })).toHaveValue(/Synthetic Journey Person/);
  await page.getByLabel('Voter ID').check();
  await page.getByRole('button', { name: 'Create request' }).click();
  const second = await generateLink(page);
  await page.getByRole('button', { name: 'Revoke link' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Revoke link' }).click();
  await expect(page.getByText('Revoked', { exact: true })).toBeVisible();
  const stranger = await (await browser.newContext()).newPage();
  await stranger.goto(second);
  await expect(stranger.getByRole('heading', { name: 'This link is invalid or has expired' })).toBeVisible();
  await customer.close();
});

test('administration: user lifecycle, policy settings, audit log, queue and platform provisioning', async ({ page, browser }) => {
  test.setTimeout(120000);
  await signIn(page, 'test-admin');
  await page.getByRole('link', { name: 'Verification queue' }).click();
  await expect(page.getByRole('heading', { name: 'Verification queue' })).toBeVisible();
  await expect(page.getByRole('tab', { name: /Pending review/ })).toBeVisible();
  await page.getByRole('tab', { name: /All open/ }).click();
  await expect(page.getByRole('link', { name: /^Review KYC-/ }).first().or(page.getByText('Nothing here'))).toBeVisible();

  await page.getByRole('link', { name: 'Settings' }).click();
  await page.getByRole('tab', { name: 'Users and roles' }).click();
  await page.getByLabel('Username').fill('synthetic.auditor');
  await page.getByRole('combobox', { name: /^Role\s+KYC Executive$/ }).click();  // MUI names selects by label + value
  await page.getByRole('option', { name: 'Auditor' }).click();
  await page.getByRole('button', { name: 'Create user' }).click();
  const temporary = await page.getByRole('textbox', { name: 'Temporary password' }).inputValue();
  expect(temporary.length).toBeGreaterThanOrEqual(12);
  await expect(page.getByRole('cell', { name: /synthetic\.auditor/ }).first()).toBeVisible();

  const auditorContext = await browser.newContext();
  const auditor = await auditorContext.newPage();
  await auditor.goto('/login');
  await auditor.getByLabel('Username').fill('synthetic.auditor');
  await auditor.getByLabel('Password').fill(temporary);
  await auditor.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(auditor.getByRole('heading', { name: 'Choose a new password' })).toBeVisible();
  await auditor.getByLabel('Temporary password').fill(temporary);
  await auditor.getByLabel(/^New password/).fill('auditor-new-password-1');
  await auditor.getByLabel('Confirm new password').fill('auditor-new-password-1');
  await auditor.getByRole('button', { name: 'Save password' }).click();
  await expect(auditor.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  await expect(auditor.getByRole('link', { name: 'Customers' })).toHaveCount(0);
  await auditor.getByRole('link', { name: 'Settings' }).click();
  await expect(auditor.getByText(/Read-only/)).toBeVisible();
  await expect(auditor.getByRole('button', { name: 'Save settings' })).toHaveCount(0);
  await auditorContext.close();

  await page.getByRole('tab', { name: 'Verification and policy' }).click();
  await page.getByLabel(/Allow reviewers to approve despite failed mandatory checks/).uncheck();
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByText('Settings saved and recorded in the audit log.')).toBeVisible();

  await page.getByRole('link', { name: 'Reports' }).click();
  await expect(page.getByRole('heading', { name: 'Reports and analytics' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Report summary' })).toContainText('Applications');
  await expect(page.getByRole('heading', { name: 'Reviewer productivity' })).toBeVisible();
  await page.getByRole('button', { name: 'Export' }).click();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('menuitem', { name: 'Applications (CSV)' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^docuverify-requests-.*\.csv$/);

  await page.getByRole('link', { name: 'Audit logs' }).click();
  await expect(page.getByRole('heading', { name: 'Audit logs' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Action' }).click();
  await page.getByRole('option', { name: 'SETTINGS UPDATED' }).click();
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await page.getByRole('button', { name: /Show details for event/ }).first().click();
  await expect(page.getByText(/allow_override/)).toBeVisible();
  await page.getByRole('button', { name: 'Verify integrity' }).click();
  await expect(page.getByText(/All signed events verified/)).toBeVisible();

  await signOut(page);
  await page.getByLabel('Username').fill('test-super');
  await page.getByLabel('Password').fill('synthetic-browser-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Banks' })).toBeVisible();
  await page.getByLabel('Bank name').fill('Synthetic Bank Two');
  await page.getByRole('button', { name: 'Create bank' }).click();
  await expect(page.getByRole('cell', { name: /Synthetic Bank Two/ }).first()).toBeVisible();
  await page.getByLabel('Administrator username for Synthetic Bank Two').fill('second.admin');
  await page.getByRole('row', { name: /Synthetic Bank Two/ }).getByRole('button', { name: 'Create' }).click();
  await expect(page.getByRole('textbox', { name: 'Temporary password' })).toBeVisible();
});
