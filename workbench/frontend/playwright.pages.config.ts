import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests/pages',
  use: {
    baseURL: 'http://127.0.0.1:4175',
    browserName: 'chromium',
    viewport: { width: 1280, height: 900 },
    trace: 'retain-on-failure',
  },
  webServer: {
    command:
      'vite preview --config vite.pages.config.ts --host 127.0.0.1 --port 4175 --strictPort',
    url: 'http://127.0.0.1:4175/lab-tour/',
    reuseExistingServer: false,
  },
})
