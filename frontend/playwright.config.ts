import { defineConfig } from '@playwright/test'

// The live smoke test runs against already-started, isolated local services.
export default defineConfig({
  testDir: 'e2e',
  timeout: 120_000,
  workers: 1,
  retries: 0,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    browserName: 'chromium',
    ...(process.env.E2E_CHROMIUM_PATH ? {launchOptions:{executablePath:process.env.E2E_CHROMIUM_PATH}} : {}),
  },
})
