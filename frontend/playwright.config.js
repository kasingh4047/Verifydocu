import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  use: { baseURL: 'http://127.0.0.1:4173' },
  webServer: {
    command: 'npm run dev -- --host 127.0.0.1 --port 4173 --strictPort',
    url: 'http://127.0.0.1:4173',
    env: { DOCUVERIFY_API_PROXY_TARGET: 'http://127.0.0.1:18765' },
    reuseExistingServer: false,
  },
});
