import { expect, type Page } from '@playwright/test';

export class SettingsPage {
  constructor(readonly page: Page) {}

  async open() {
    await this.page.goto('/bank/settings');
    await expect(this.limit('Urgent')).toBeVisible();
  }

  limit(priority: 'Urgent' | 'High' | 'Normal' | 'Low') { return this.page.getByLabel(`${priority} priority (hours)`); }

  async save() {
    await this.page.getByRole('button', { name: 'Save settings' }).click();
    await expect(this.page.getByText('Settings saved and recorded in the audit log.')).toBeVisible();
  }
}
