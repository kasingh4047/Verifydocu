import { test, expect } from '@playwright/test';
import { LoginPage } from '../pages/LoginPage';
import { QueuePage } from '../pages/QueuePage';
import { data, getJson, getRequest, settingsUpdate, signedIn } from '../support/api';

const ids = (queue: { items: { id: string }[] }) => queue.items.map((item) => item.id).sort();

test('TC-SEC-001 signed-out users get nothing', async () => {
  const visitor = await signedIn();
  for (const path of ['/api/review-queue', '/api/kyc-requests/late', '/api/settings', '/api/audit-events']) {
    expect((await visitor.get(path)).status(), path).toBe(401);
  }
});

test('TC-SEC-002 one bank cannot see or change another bank’s reviews', async () => {
  const other = await signedIn('qa-other-admin');
  const queue = await getJson(other, '/api/review-queue', { view: 'all' });
  expect(ids(queue)).toEqual(['other-bank']);
  expect(queue.counts.overdue).toBe(1);
  expect((await other.get('/api/kyc-requests/late')).status()).toBe(404);
  expect((await other.post('/api/kyc-requests/late/priority', { data: { priority: 'LOW', version: 1 } })).status()).toBe(404);
});

test('TC-SEC-003 a reviewer sees only their own reviews', async () => {
  const reviewer = await signedIn('qa-reviewer');
  const queue = await getJson(reviewer, '/api/review-queue', { view: 'all' });
  expect(ids(queue)).toEqual(['early', 'inside-window', 'late']);
  expect(queue.counts).toMatchObject({ overdue: 1, due_soon: 1, unassigned: 0 });
  expect((await reviewer.get('/api/kyc-requests/just-late')).status()).toBe(404);
});

test('TC-SEC-004 only a bank admin can change the time limits', async () => {
  const current = await getJson(await signedIn('qa-admin'), '/api/settings');
  const body = Object.fromEntries(data.settingsFields.map((name: string) => [name, current[name]]));
  for (const role of ['qa-reviewer', 'qa-executive', 'qa-auditor', 'qa-super'] as const) {
    expect((await (await signedIn(role)).put('/api/settings', { data: body })).status(), role).toBe(403);
  }
});

test('TC-SEC-005 reviewers and auditors cannot change priority, and a platform admin cannot open the queue', async () => {
  for (const role of ['qa-reviewer', 'qa-auditor'] as const) {
    const client = await signedIn(role);
    expect((await client.post('/api/kyc-requests/late/priority', { data: { priority: 'LOW', version: 1 } })).status(), role).toBe(403);
  }
  expect((await (await signedIn('qa-super')).get('/api/review-queue')).status()).toBe(403);
});

test('TC-SEC-006 changes sent from another website are refused', async () => {
  for (const origin of [null, 'https://example.invalid']) {
    const client = await signedIn('qa-admin', origin);
    expect((await settingsUpdate(client)).status(), String(origin)).toBe(403);
    expect((await client.post('/api/kyc-requests/late/priority', { data: { priority: 'LOW', version: 1 } })).status()).toBe(403);
  }
  expect((await getRequest(await signedIn('qa-admin'), 'late')).priority).toBe('NORMAL');
});

test('TC-SEC-007 hostile search text never breaks the API or returns extra rows', async () => {
  const admin = await signedIn('qa-admin');
  for (const search of data.hostileSearches) {
    const response = await admin.get('/api/review-queue', { params: { view: 'all', search } });
    expect(response.status(), JSON.stringify(search)).toBe(200);
    expect((await response.json()).items, JSON.stringify(search)).toEqual([]);
  }
  // SQLite reads a NUL character as the end of the text, so this matches everything in the user's own bank.
  const nul = await getJson(admin, '/api/review-queue', { view: 'all', search: String.fromCharCode(0) });
  for (const item of nul.items) expect(item.bank_id).toBe('qa-bank');
});

test('TC-SEC-008 code in a customer name is shown as text and never runs', async ({ page }) => {
  await new LoginPage(page).signIn('qa-admin');
  await new QueuePage(page).open();
  await expect(page.getByText('<img src=x onerror=window.hacked=1>')).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { hacked?: number }).hacked)).toBeUndefined();
});
