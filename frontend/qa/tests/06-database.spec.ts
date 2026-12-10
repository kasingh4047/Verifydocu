import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { test, expect } from '@playwright/test';

// Last on purpose: it checks the data that all the earlier tests left behind.
test('TC-DB-001 the stored data follows every review deadline rule', () => {
  const root = path.resolve(import.meta.dirname, '..');
  const database = readFileSync(path.join(root, '../test-results/release-db-18766.txt'), 'utf-8');
  const run = spawnSync(process.env.DOCUVERIFY_TEST_PYTHON || 'python', [path.join(root, 'sql/run_checks.py'), database], { encoding: 'utf-8' });
  expect(run.stdout.match(/^ok/gm)?.length, run.stdout + run.stderr).toBe(7);
  expect(run.status).toBe(0);
});
