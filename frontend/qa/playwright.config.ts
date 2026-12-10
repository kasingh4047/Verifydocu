import { defineConfig } from '@playwright/test';

// Release suite: real API and real website against a throwaway, seeded database.
// Separate ports, so it never touches a running copy of the app or the other browser tests.
export default defineConfig({
  testDir: './tests',
  // The tests share one seeded database, so they run one at a time.
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  outputDir: '../test-results/release',
  reporter: [['list'], ['json', { outputFile: '../test-results/release-results.json' }]],
  use: {
    baseURL: 'http://127.0.0.1:4174',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `"${process.env.DOCUVERIFY_TEST_PYTHON || 'python'}" support/seeded_server.py`,
      cwd: import.meta.dirname,
      url: 'http://127.0.0.1:18766/api/health',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 4174 --strictPort',
      cwd: `${import.meta.dirname}/..`,
      url: 'http://127.0.0.1:4174',
      env: { DOCUVERIFY_API_PROXY_TARGET: 'http://127.0.0.1:18766' },
      reuseExistingServer: !process.env.CI,
    },
  ],
});
