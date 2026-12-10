import { expect, type Page } from '@playwright/test';

export class QueuePage {
  constructor(readonly page: Page) {}

  async open() {
    await this.page.goto('/bank/queue');
    await expect(this.page.getByRole('heading', { name: 'Verification queue' })).toBeVisible();
    await expect(this.page.getByRole('tab').first()).toContainText(/\d/); // counts have loaded
  }

  tab(name: string) { return this.page.getByRole('tab', { name: new RegExp(`^${name}`) }); }
  row(customer: string) { return this.page.getByRole('row').filter({ hasText: customer }); }
  rows() { return this.page.locator('tbody tr'); }

  async count(tab: string) { return Number((await this.tab(tab).innerText()).match(/\d+/)?.[0]); }

  private async settled(action: () => Promise<unknown>) {
    const response = this.page.waitForResponse((r) => r.url().includes('/api/review-queue') && r.ok());
    await action();
    await response;
  }

  openTab(name: string) { return this.settled(() => this.tab(name).click()); }

  async sortBy(label: string) {
    await this.page.getByRole('combobox', { name: 'Sort by' }).click();
    await this.settled(() => this.page.getByRole('option', { name: label }).click());
  }

  async setPriority(customer: string, label: string) {
    await this.row(customer).getByRole('combobox').first().click();
    await this.settled(() => this.page.getByRole('option', { name: label, exact: true }).click());
  }
}
