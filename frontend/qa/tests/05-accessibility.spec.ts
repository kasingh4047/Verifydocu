import AxeBuilder from '@axe-core/playwright';
import { test, expect, type Page } from '@playwright/test';
import { LoginPage } from '../pages/LoginPage';
import { QueuePage } from '../pages/QueuePage';

/** Serious and critical WCAG 2.1 A/AA problems, as short readable lines. */
async function problems(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  return violations.filter(({ impact }) => impact === 'serious' || impact === 'critical')
    .flatMap(({ id, nodes }) => nodes.map(({ target, failureSummary }) => `${id} ${target.join(' ')}: ${failureSummary?.split('\n')[1]?.trim()}`));
}

const pages = [
  ['TC-A11Y-001', 'verification queue', '/bank/queue', 'Verification queue'],
  ['TC-A11Y-002', 'settings', '/bank/settings', /settings/i],
  ['TC-A11Y-003', 'request details', '/bank/requests/late', 'KYC request'],
] as const;

for (const [id, name, path, heading] of pages) {
  test(`${id} the ${name} page has no serious accessibility problems`, async ({ page }) => {
    test.fail(); // Known defect DEF-003. Remove this line once it is fixed.
    await new LoginPage(page).signIn('qa-admin');
    await page.goto(path);
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible();
    await page.waitForLoadState('networkidle');
    expect(await problems(page)).toEqual([]);
  });
}

test('TC-A11Y-004 the queue tabs work with the keyboard alone', async ({ page }) => {
  await new LoginPage(page).signIn('qa-admin');
  const queue = new QueuePage(page);
  await queue.open();
  await queue.tab('Pending review').focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await expect(queue.tab('Overdue')).toHaveAttribute('aria-selected', 'true');
});
