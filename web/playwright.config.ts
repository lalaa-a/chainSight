import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end checks of the dashboard in mock mode (the sample-data demo): no API needed, so they are
 * deterministic. They run against a production build on port 3100, apart from any `next dev` server.
 * Live mode is checked by hand against a local API (docs/ui/ui-backend-integration.md §11).
 */
const PORT = 3100;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run build && npm run start -- -p ${PORT}`,
    url: `http://localhost:${PORT}/login`,
    reuseExistingServer: false,
    timeout: 240_000,
    env: { CHAINSIGHT_API_MODE: "mock" },
  },
});
