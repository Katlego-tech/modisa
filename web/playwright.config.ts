import { defineConfig, devices } from "@playwright/test";

// Two servers. "live" runs the app on the live API client with every /api call answered in the
// test by the demo engine (tests/support/api.ts), so the tests see real requests; "demo" runs
// the app in its demo mode, as the owner sees it with no backend.
const LIVE_PORT = 5181;
const DEMO_PORT = 5182;

export default defineConfig({
  testDir: "tests",
  testMatch: "*.spec.ts",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { trace: "retain-on-failure" },
  projects: [
    {
      name: "live",
      testIgnore: "demo.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${LIVE_PORT}`, viewport: { width: 1440, height: 900 } },
    },
    {
      name: "demo",
      testMatch: "demo.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${DEMO_PORT}`, viewport: { width: 1440, height: 900 } },
    },
  ],
  webServer: [
    {
      command: `npx vite --port ${LIVE_PORT} --strictPort`,
      url: `http://localhost:${LIVE_PORT}`,
      env: { VITE_MODISA_API: "live", VITE_MODISA_API_URL: "" },
      reuseExistingServer: !process.env.CI,
    },
    {
      command: `npx vite --port ${DEMO_PORT} --strictPort`,
      url: `http://localhost:${DEMO_PORT}`,
      env: { VITE_MODISA_API: "demo" },
      reuseExistingServer: !process.env.CI,
    },
  ],
});
