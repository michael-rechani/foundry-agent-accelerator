import { defineConfig } from '@playwright/test'

const url = 'http://127.0.0.1:4176'

export default defineConfig({
  testDir: './tests/pages',
  testMatch: '**/front-screens.capture.ts',
  workers: 1,
  use: { baseURL: url },
  webServer: {
    command: 'npm run preview -- --host 127.0.0.1 --port 4176 --strictPort',
    url,
    reuseExistingServer: false,
  },
})
