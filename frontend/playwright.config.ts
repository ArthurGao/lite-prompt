import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

// The e2e backend (backend tests/e2e/fixture_server.py) builds a scripted git repo under .e2e/,
// writes .e2e/fixture.json before it listens, and serves the built dist/ on port 8782 (registered
// in the KB ports registry). `pnpm e2e` builds first; CI runs Playwright right after its build.
const here = (p: string) => fileURLToPath(new URL(p, import.meta.url))
export const E2E = here('./.e2e')
const PORT = 8782

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
    // the repo page's first-visit hint is dismissed, as for a returning visitor (src/lib/hint.ts)
    storageState: {
      cookies: [],
      origins: [
        {
          origin: `http://127.0.0.1:${PORT}`,
          localStorage: [{ name: 'lite-prompt:hint-dismissed', value: '1' }],
        },
      ],
    },
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: [
      `uv run --directory ${here('../backend')} python -m tests.e2e.fixture_server`,
      // --assist: the prompt assistant over lite-model's FakeModel (local mode, no code; e2e/assist.spec.ts)
      `--root ${E2E} --static ${here('./dist')} --port ${PORT} --assist`,
    ].join(' '),
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
