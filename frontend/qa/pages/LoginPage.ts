import { expect, type Page } from '@playwright/test';
import { PASSWORD, type Role } from '../support/api';

export class LoginPage {
  constructor(private readonly page: Page) {}

  async submit(user: Role, password: string) {
    await this.page.goto('/login');
    await this.page.getByLabel('Username').fill(user);
    await this.page.getByLabel('Password').fill(password);
    await this.page.getByRole('button', { name: 'Sign in', exact: true }).click();
  }

  async signIn(user: Role) {
    await this.submit(user, PASSWORD);
    await expect(this.page).toHaveURL(/\/bank/);
  }
}
