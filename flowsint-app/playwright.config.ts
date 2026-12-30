import { defineConfig, devices } from '@playwright/test'

/**
 * The real interface, API and worker, see docs/developers/e2e.md.
 * Ports are not those of the development, both can run at once.
 */
const API = 'http://127.0.0.1:5052'
const APP = 'http://localhost:5174'

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'e2e/results',
  // One worker and one graph for everyone
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [['list'], ['html', { outputFolder: 'e2e/report' }]] : 'list',
  use: {
    ...devices['Desktop Chrome'],
    baseURL: APP,
    locale: 'ru-RU',
    timezoneId: 'UTC',
    viewport: { width: 1440, height: 900 },
    actionTimeout: 15_000,
    navigationTimeout: 15_000,
    trace: 'retain-on-failure'
  },
  projects: [
    { name: 'journey', testMatch: '*.spec.ts' },
    // Not a test: takes the pictures of the tutorial, `yarn tutorial:pictures`
    { name: 'pictures', testMatch: 'tutorial.pictures.ts' }
  ],
  webServer: [
    {
      command: 'uv run python -m tests.stand',
      cwd: '../flowsint-api',
      env: {
        STAND_PORT: '5052',
        // The progress of the analysis has to be seen
        STAND_MODEL_DELAY: '1.5',
        // A worker takes tasks of whoever uses the same database, a stand by hand has 9
        STAND_REDIS_URL: process.env.STAND_REDIS_URL ?? 'redis://127.0.0.1:6379/8',
        ALLOWED_ORIGINS: APP
      },
      url: `${API}/health`,
      timeout: 60_000,
      stdout: 'pipe',
      gracefulShutdown: { signal: 'SIGTERM', timeout: 10_000 }
    },
    {
      command:
        'vite build --outDir e2e/dist --logLevel warn && vite preview --outDir e2e/dist --port 5174 --strictPort',
      env: { VITE_API_URL: API, BROWSER: 'none' },
      url: APP,
      timeout: 240_000
    }
  ]
})
