import { test, expect } from '@playwright/test';
import { LoginPage } from '../pages/LoginPage';
import { QueuePage } from '../pages/QueuePage';
import { getJson, signedIn } from '../support/api';

test('TC-SMK-001 the API is up', async () => {
  await getJson(await signedIn(), '/api/health');
});

test('TC-SMK-002 a user can sign in and open the verification queue', async ({ page }) => {
  await new LoginPage(page).signIn('qa-admin');
  const queue = new QueuePage(page);
  await queue.open();
  await expect(queue.row('Synthetic Late')).toBeVisible();
});

test('TC-SMK-003 a wrong password is refused with a clear message', async ({ page }) => {
  await new LoginPage(page).submit('qa-admin', 'not-the-password');
  await expect(page.getByText('Invalid username or password.')).toBeVisible();
});
