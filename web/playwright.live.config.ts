import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end checks against a real stack (dashboard in live mode, API, worker, Postgres), started
 * separately: in CI by Docker Compose, locally by compose or by hand (docs/ui/ui-backend-integration.md §11).
 *
 *   CS_LIVE_URL=http://localhost:3000 CS_LIVE_API=http://localhost:8000 \
 *   CS_ADMIN_EMAIL=... CS_ADMIN_PASSWORD=... npm run test:e2e:live
 *
 * Each run creates its own project, so it can repeat against the same database.
 */
export default defineConfig({
  testDir: "e2e-live",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? "github" : "list",
  timeout: 180_000,
  use: { baseURL: process.env.CS_LIVE_URL ?? "http://localhost:3000", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
