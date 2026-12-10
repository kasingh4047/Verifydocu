import { test, expect } from '@playwright/test';
import { LoginPage } from '../pages/LoginPage';
import { QueuePage } from '../pages/QueuePage';
import { SettingsPage } from '../pages/SettingsPage';
import { data, getJson, restoreLimits, signedIn } from '../support/api';

let queue: QueuePage;
test.beforeEach(async ({ page }) => {
  await new LoginPage(page).signIn('qa-admin');
  queue = new QueuePage(page);
});

test('TC-UI-001 the queue shows Overdue, Due soon and On time with the time left', async () => {
  await queue.open();
  await expect(queue.row('Synthetic Late')).toContainText(/Overdue · 3 h late/);
  await expect(queue.row('Synthetic Inside')).toContainText(/Due soon · 5 h left/);
  await expect(queue.row('Synthetic Early')).toContainText(/On time · 2[12] h left/);
});

test('TC-UI-002 each deadline tab lists as many reviews as its number says', async () => {
  await queue.open();
  for (const tab of ['Overdue', 'Due soon']) {
    await queue.openTab(tab);
    await expect(queue.rows()).toHaveCount(await queue.count(tab));
    for (const row of await queue.rows().all()) await expect(row).toContainText(`${tab} ·`);
  }
});

test('TC-UI-003 sorting by review deadline puts the latest review first', async () => {
  await queue.open();
  await queue.sortBy('Review deadline');
  await expect(queue.rows().first()).toContainText('Synthetic Late');
});

test('TC-UI-004 the request page shows the review deadline, and a decided request shows none', async ({ page }) => {
  await page.goto('/bank/requests/late');
  await expect(page.getByText('Review deadline')).toBeVisible();
  await expect(page.getByText(/Overdue · 3 h late/)).toBeVisible();
  await page.goto('/bank/requests/decided');
  await expect(page.getByRole('heading', { name: 'KYC request' })).toBeVisible();
  await expect(page.getByText('Review deadline')).toHaveCount(0);
});

test('TC-E2E-001 raising the priority in the queue makes an old review overdue everywhere', async ({ page }) => {
  await queue.open();
  await expect(queue.row('Synthetic Priorityui')).toContainText('On time');
  const before = await queue.count('Overdue');
  await queue.setPriority('Synthetic Priorityui', 'Urgent');
  await expect(queue.row('Synthetic Priorityui')).toContainText('Overdue');
  await expect.poll(() => queue.count('Overdue')).toBe(before + 1);
  await page.goto('/bank/requests/priority-ui');
  await expect(page.getByText(/Overdue ·/)).toBeVisible();
});

test('TC-E2E-002 new time limits are saved, still there after a reload, and in the audit log', async ({ page }) => {
  const settings = new SettingsPage(page);
  const admin = await signedIn('qa-admin');
  await restoreLimits(admin);
  try {
    await settings.open();
    await settings.limit('Normal').fill('48');
    await settings.save();
    await page.reload();
    await expect(settings.limit('Normal')).toHaveValue('48');
    const [event] = (await getJson(admin, '/api/audit-events', { action: 'SETTINGS_UPDATED' })).items;
    expect(event.details.changes).toEqual({ sla_normal_hours: { from: data.defaultLimits.sla_normal_hours, to: 48 } });
  } finally {
    await restoreLimits(admin);
  }
});

test('TC-UI-005 the queue page does not scroll sideways on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await queue.open();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});
