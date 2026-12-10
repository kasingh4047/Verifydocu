import { readFileSync } from 'node:fs';
import { expect, request, type APIRequestContext } from '@playwright/test';

export const API = 'http://127.0.0.1:18766';
export const ORIGIN = 'http://127.0.0.1:4174';
export const PASSWORD = 'synthetic-browser-password';
export const data = JSON.parse(readFileSync(new URL('../test-data.json', import.meta.url), 'utf-8'));

export type Role = 'qa-admin' | 'qa-reviewer' | 'qa-executive' | 'qa-auditor' | 'qa-other-admin' | 'qa-super';

/** An API client signed in as one synthetic user. Without a user it is signed out. */
export async function signedIn(user?: Role, origin: string | null = ORIGIN): Promise<APIRequestContext> {
  const client = await request.newContext({ baseURL: API, extraHTTPHeaders: origin ? { Origin: origin } : {} });
  if (user) {
    const response = await client.post('/api/auth/login', { data: { username: user, password: PASSWORD }, headers: { Origin: ORIGIN } });
    expect(response.status(), `sign in as ${user}`).toBe(204);
  }
  return client;
}

export async function getJson(client: APIRequestContext, path: string, params: Record<string, string | number> = {}) {
  const response = await client.get(path, { params });
  expect(response.status(), `GET ${path}`).toBe(200);
  return response.json();
}

export const getRequest = (client: APIRequestContext, id: string) => getJson(client, `/api/kyc-requests/${id}`);

/** Settings as the update endpoint accepts them: the current values with some replaced. */
export async function settingsUpdate(client: APIRequestContext, changes: Record<string, unknown> = {}) {
  const current = await getJson(client, '/api/settings');
  const payload = Object.fromEntries(data.settingsFields.map((name: string) => [name, current[name]]));
  return client.put('/api/settings', { data: { ...payload, ...changes } });
}

export async function restoreLimits(client: APIRequestContext) {
  const current = await getJson(client, '/api/settings');
  // Saving without a change is refused by design (409 "No changes to save").
  if (Object.entries(data.defaultLimits).every(([name, value]) => current[name] === value)) return;
  expect((await settingsUpdate(client, data.defaultLimits)).status()).toBe(200);
}
