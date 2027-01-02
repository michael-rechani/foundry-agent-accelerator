import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { defineConfig } from '@playwright/test'

// Browser test against the real Lab backend. The backend is started by
// workbench/tests/browser_e2e_server.py with a fake model, so it needs the
// built frontend (npm run build) and no Azure access. The mocked-API specs in
// ./tests use playwright.config.ts instead.
const port = 4175
const origin = `https://127.0.0.1:${port}`
// The server writes every log line here. The spec reads it back.
process.env.E2E_LOG_FILE ??= join(tmpdir(), 'lab-e2e-server.log')

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {
    baseURL: origin,
    // The server uses a throwaway self-signed certificate, because private
    // mode only accepts HTTPS.
    ignoreHTTPSErrors: true,
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'desktop',
      use: { browserName: 'chromium', viewport: { width: 1440, height: 1000 } },
    },
  ],
  webServer: {
    command: 'python ../tests/browser_e2e_server.py',
    env: {
      ...(process.env as Record<string, string>),
      PYTHONPATH: '..',
      E2E_PORT: String(port),
      E2E_LAB_EVALUATIONS_ENABLED: 'true',
    },
    url: `${origin}/api/config`,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
