import { defineConfig, devices } from "@playwright/test";
import { SIGNIN_POOL } from "./tests/support/cognito";

// Two servers. "live" runs the app on the live API client with every /api call answered in the
// test by the demo engine (tests/support/api.ts), so the tests see real requests; "demo" runs
// the app in its demo mode, as the owner sees it with no backend.
const LIVE_PORT = 5181;
const DEMO_PORT = 5182;
// Live mode with Cognito sign-in; the tests answer cognito-idp themselves, so no AWS is reached.
const SIGNIN_PORT = 5183;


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
      testIgnore: ["demo.spec.ts", "live-signin.spec.ts"],
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${LIVE_PORT}`, viewport: { width: 1440, height: 900 } },
    },
    {
      name: "demo",
      testMatch: "demo.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${DEMO_PORT}`, viewport: { width: 1440, height: 900 } },
    },
    {
      name: "live-signin",
      testMatch: "live-signin.spec.ts",
      use: { ...devices["Desktop Chrome"], baseURL: `http://localhost:${SIGNIN_PORT}`, viewport: { width: 1440, height: 900 } },
    },
  ],
  webServer: [
    {
      command: `npx vite --port ${LIVE_PORT} --strictPort`,
      url: `http://localhost:${LIVE_PORT}`,
      // The live API client against the stubbed /api; Cognito cannot be reached from a test, so
      // this server signs in as the demo technician (VITE_MODISA_TEST_AUTH, see src/config.ts).
      env: { VITE_MODISA_API: "live", VITE_MODISA_API_URL: "", VITE_MODISA_TEST_AUTH: "demo" },
      reuseExistingServer: !process.env.CI,
    },
    {
      command: `npx vite --port ${DEMO_PORT} --strictPort`,
      url: `http://localhost:${DEMO_PORT}`,
      env: { VITE_MODISA_API: "demo" },
      reuseExistingServer: !process.env.CI,
    },
    {
      command: `npx vite --port ${SIGNIN_PORT} --strictPort`,
      url: `http://localhost:${SIGNIN_PORT}`,
      env: {
        VITE_MODISA_API: "live",
        VITE_MODISA_API_URL: "",
        VITE_MODISA_REGION: SIGNIN_POOL.region,
        VITE_MODISA_USER_POOL_ID: SIGNIN_POOL.userPoolId,
        VITE_MODISA_USER_POOL_CLIENT_ID: SIGNIN_POOL.clientId,
        MODISA_VITE_CACHE: "live-signin",
      },
      reuseExistingServer: !process.env.CI,
    },
  ],
});
