import { test, expect, type APIRequestContext } from '@playwright/test';
import { data, getJson, getRequest, restoreLimits, settingsUpdate, signedIn } from '../support/api';

let admin: APIRequestContext;
test.beforeAll(async () => { admin = await signedIn('qa-admin'); });
test.afterAll(async () => { await restoreLimits(admin); });

test('TC-API-001 status is right on each side of the deadline and of the due-soon window', async () => {
  const expected = { late: 'OVERDUE', 'just-late': 'OVERDUE', 'inside-window': 'DUE_SOON', 'outside-window': 'ON_TIME', early: 'ON_TIME', checking: 'ON_TIME' };
  for (const [id, status] of Object.entries(expected)) expect((await getRequest(admin, id)).sla_status, id).toBe(status);
});

test('TC-API-002 a decided request has no review deadline', async () => {
  expect(await getRequest(admin, 'decided')).toMatchObject({ sla_status: null, sla_due_at: null });
});

test('TC-API-003 every tab count matches the rows in that tab', async () => {
  const { counts } = await getJson(admin, '/api/review-queue');
  for (const [view, count] of Object.entries(counts)) {
    const result = await getJson(admin, '/api/review-queue', { view, page_size: 100 });
    expect(result.items.length, view).toBe(count);
    if (view === 'overdue' || view === 'due_soon') {
      for (const item of result.items) expect(item.sla_status, item.id).toBe(view.toUpperCase());
    }
  }
});

test('TC-API-004 sorting by deadline puts the earliest deadline first across pages', async () => {
  const items = [];
  for (const page of [1, 2, 3]) items.push(...(await getJson(admin, '/api/review-queue', { view: 'all', sort: 'deadline', page, page_size: 4 })).items);
  const due = items.map((item) => item.sla_due_at);
  expect(due.length).toBe(9);
  expect(due).toEqual([...due].sort());
  expect(new Set(items.map((item) => item.id)).size).toBe(items.length);
});

test('TC-API-005 changing priority recalculates the deadline, and an old version is refused', async () => {
  const before = await getRequest(admin, 'priority-api');
  expect(before.sla_status).toBe('ON_TIME');
  const send = (priority: string, version: number) => admin.post('/api/kyc-requests/priority-api/priority', { data: { priority, version } });
  const urgent = await (await send('URGENT', before.version)).json();
  expect(urgent).toMatchObject({ priority: 'URGENT', sla_status: 'OVERDUE' });
  expect((await send('LOW', before.version)).status()).toBe(409);
  expect((await send('CRITICAL', urgent.version)).status()).toBe(422);
  const restored = await send('NORMAL', urgent.version);
  expect(restored.status(), await restored.text()).toBe(200);
  expect((await restored.json()).sla_due_at).toBe(before.sla_due_at);
});

for (const { name, limits } of data.acceptedLimits) {
  test(`TC-API-006 valid time limits are accepted: ${name}`, async () => {
    const response = await settingsUpdate(admin, limits);
    expect(response.status()).toBe(200);
    expect(await response.json()).toMatchObject(limits);
  });
}

for (const { name, limits } of data.rejectedLimits) {
  test(`TC-API-007 invalid time limits are refused: ${name}`, async () => {
    await restoreLimits(admin);
    expect((await settingsUpdate(admin, limits)).status()).toBe(422);
    expect(await getJson(admin, '/api/settings')).toMatchObject(data.defaultLimits);
  });
}

test('TC-API-008 invalid queue filters are refused', async () => {
  for (const params of data.rejectedQueueQueries) {
    expect((await admin.get('/api/review-queue', { params })).status(), JSON.stringify(params)).toBe(422);
  }
});

test('TC-API-009 changing the time limits does not relabel reviews that already have a deadline', async () => {
  test.fail(); // Known defect DEF-002. Remove this line once it is fixed.
  // The settings page promises: "Changes apply to new submissions; deadlines already given do not move."
  await restoreLimits(admin);
  const before = await getRequest(admin, 'early'); // about 23 of its 24 hours are left
  expect(before.sla_status).toBe('ON_TIME');
  expect((await settingsUpdate(admin, { sla_normal_hours: 120, sla_low_hours: 120 })).status()).toBe(200);
  const after = await getRequest(admin, 'early');
  expect(after.sla_due_at).toBe(before.sla_due_at);
  expect(after.sla_status).toBe('ON_TIME');
});
