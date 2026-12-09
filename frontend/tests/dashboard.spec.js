import { test, expect } from '@playwright/test';

// Dashboard UI tests with mocked API responses, so values, empty states and
// error handling are deterministic. Backend scoping is covered by pytest.
const user = { id: 'u1', username: 'synthetic-admin', role: 'BANK_ADMIN', bank_id: 'b1', bank_name: 'Synthetic Bank', permissions: [] };
const summary = { total: 12, pending: 5, in_progress: 1, completed: 3, rejected: 2, requiring_review: 1, awaiting_customer: 4, correction_required: 1 };
const request = (id, name, status) => ({
  id, reference: `KYC-261117-${id.slice(-6)}`, customer_reference: 'CUS-SYNTH001', priority: 'NORMAL', allowed_transitions: [], bank_id: 'b1', customer_id: `c-${id}`, customer_name: name, created_by: 'u1', assigned_reviewer_id: null, reviewer_name: null,
  due_date: null, required_documents: ['PAN_CARD'], status, remarks: null, created_at: '2026-11-17T10:00:00', updated_at: '2026-11-17T10:00:00', version: 1,
});
const buckets = (count) => Array.from({ length: count }, (_, index) => ({ start: `2026-11-${String(index + 1).padStart(2, '0')}`, created: index % 3, approved: index % 2, rejected: 0 }));

async function mockApi(page, overrides = {}) {
  const calls = [];
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url());
    calls.push(url.pathname + url.search);
    const respond = (json, status = 200) => route.fulfill({ status, json });
    if (url.pathname in overrides) return overrides[url.pathname](route, url);
    switch (url.pathname) {
      case '/api/auth/me': return respond(user);
      case '/api/dashboard/summary': return respond(summary);
      case '/api/kyc-requests': return respond({ items: [], total: 4, page: 1, page_size: 1 });
      case '/api/notifications': return respond({ items: [], unread: 0 });
      case '/api/dashboard/check-failures': return respond({ checked_requests: 4, checks: [{ check_name: 'Name vs customer-declared', requests: 2 }] });
      case '/api/dashboard/performance': return respond({ approved: 3, rejected: 2, decided: 5, approval_rate: 60, average_turnaround_hours: 26.5, turnaround_sample_size: 5 });
      case '/api/dashboard/trends': return respond({ period: url.searchParams.get('period'), buckets: buckets(url.searchParams.get('period') === 'daily' ? 14 : 12) });
      case '/api/dashboard/recent-requests':
        return respond(url.searchParams.get('status') === 'PENDING_REVIEW'
          ? { items: [request('KYC-REVIEW0001', 'Synthetic Queue Person', 'PENDING_REVIEW')], total: 1, page: 1, page_size: 5 }
          : { items: [request('KYC-RECENT0001', 'Synthetic Recent Person', 'INITIATED')], total: 1, page: 1, page_size: 6 });
      default: return respond({ detail: 'Not mocked' }, 404);
    }
  });
  return calls;
}

test('dashboard renders API-backed KPIs, charts and queues', async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto('/bank');
  await expect(page.getByRole('heading', { name: 'Bank dashboard' })).toBeVisible();
  const metrics = page.getByRole('region', { name: 'Key metrics' });
  for (const [label, value] of [['Total KYC Requests', '12'], ['Pending verification', '5'], ['Manual review', '1'], ['Approved', '3'], ['Rejected', '2']]) {
    await expect(metrics.getByText(label, { exact: true }).locator('..').locator('..')).toContainText(value);
  }
  await expect(page.getByText('60%')).toBeVisible();
  await expect(page.getByText('26.5 h')).toBeVisible();
  await expect(page.getByText('Synthetic Recent Person')).toBeVisible();
  await expect(page.getByText('Synthetic Queue Person')).toBeVisible();
  await expect(page.getByText('Synthetic Bank').first()).toBeVisible();
  await expect(page.getByRole('list', { name: 'Failed checks' })).toContainText('Name vs customer-declared');
  await expect(page.getByRole('table', { name: 'KYC request trends, daily' })).toHaveCount(1);

  await page.getByRole('button', { name: 'Weekly' }).click();
  await expect(page.getByRole('table', { name: 'KYC request trends, weekly' })).toHaveCount(1);
  expect(calls).toContain('/api/dashboard/trends?period=weekly');

  await expect(page.getByRole('link', { name: 'Verification queue' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Reports' })).toBeVisible();

  await page.getByRole('button', { name: /^Notifications/ }).click();
  await expect(page.getByText('You are all caught up.')).toBeVisible();
});

test('dashboard shows honest empty states without decisions or requests', async ({ page }) => {
  await mockApi(page, {
    '/api/dashboard/summary': (route) => route.fulfill({ json: { total: 0, pending: 0, in_progress: 0, completed: 0, rejected: 0, requiring_review: 0, awaiting_customer: 0, correction_required: 0 } }),
    '/api/dashboard/performance': (route) => route.fulfill({ json: { approved: 0, rejected: 0, decided: 0, approval_rate: null, average_turnaround_hours: null, turnaround_sample_size: 0 } }),
    '/api/dashboard/trends': (route, url) => route.fulfill({ json: { period: url.searchParams.get('period'), buckets: buckets(14).map((bucket) => ({ ...bucket, created: 0, approved: 0 })) } }),
    '/api/dashboard/recent-requests': (route) => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 6 } }),
    '/api/dashboard/check-failures': (route) => route.fulfill({ json: { checked_requests: 0, checks: [] } }),
  });
  await page.goto('/bank');
  await expect(page.getByText('No requests decided yet')).toBeVisible();
  await expect(page.getByText('Measured once requests are decided')).toBeVisible();
  await expect(page.getByText('No requests created or decided in this range.')).toBeVisible();
  await expect(page.getByText('Review queue is clear')).toBeVisible();
  await expect(page.getByText('No requests yet')).toBeVisible();
  await expect(page.getByText('No verification data yet')).toBeVisible();
  await expect(page.getByText('0%')).toHaveCount(0);
});

test('dashboard reports API failures and recovers on retry', async ({ page }) => {
  let failPerformance = true;
  await mockApi(page, {
    '/api/dashboard/performance': (route) => failPerformance
      ? route.fulfill({ status: 500, json: { detail: 'Performance metrics are unavailable.' } })
      : route.fulfill({ json: { approved: 1, rejected: 0, decided: 1, approval_rate: 100, average_turnaround_hours: 0.5, turnaround_sample_size: 1 } }),
  });
  await page.goto('/bank');
  const card = page.getByRole('region', { name: 'Verification performance' });
  await expect(card.getByText('Performance metrics are unavailable.')).toBeVisible();
  failPerformance = false;
  await card.getByRole('button', { name: 'Retry' }).click();
  await expect(card.getByText('100%')).toBeVisible();
  await expect(card.getByText('30 min')).toBeVisible();
});

test('reviewer dashboard is scoped and mobile layout does not overflow', async ({ page }) => {
  await mockApi(page, { '/api/auth/me': (route) => route.fulfill({ json: { ...user, role: 'BANK_REVIEWER', username: 'synthetic-reviewer' } }) });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/bank');
  await expect(page.getByText('Figures cover the requests assigned to you.', { exact: false })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Create request' })).toHaveCount(0);
  await expect(page.getByRole('table', { name: 'KYC request trends, daily' })).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.getByRole('button', { name: 'Open navigation' }).click();
  await expect(page.getByRole('link', { name: 'Customers' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'KYC requests' })).toBeVisible();
});
