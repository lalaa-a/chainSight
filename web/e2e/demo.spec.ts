import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

const DEMO_ANSWER = "The sample-data demo does not save changes.";

test.beforeEach(async ({ page }) => signIn(page));

test("runs list to a run and a step's details", async ({ page }) => {
  await page.goto("/p/acme-support/runs");
  await page.locator("tbody a[href^='/p/acme-support/runs/']").first().click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{32}$/);
  await expect(page.getByText("Trace id", { exact: true })).toBeVisible();
  const steps = page.locator("#steps");
  await steps.locator("a[href^='?step=']").first().click();
  await expect(page.locator("dialog[open]")).toBeVisible();
  await expect(page).toHaveURL(/\?step=/);
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
});

test("new project derives its slug and the demo does not save it", async ({ page }) => {
  await page.getByLabel("Name").fill("Night Shift Agents!");
  await expect(page.getByLabel("Slug")).toHaveValue("night-shift-agents");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.locator("#new-project").getByRole("alert")).toContainText(DEMO_ANSWER);
  await expect(page.getByLabel("Name")).toHaveValue("Night Shift Agents!");
});

test("settings forms answer that the demo does not save", async ({ page }) => {
  await page.goto("/p/acme-support/settings");

  await page.getByLabel("Label").fill("demo key");
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.locator("#keys p[role=alert]")).toContainText(DEMO_ANSWER);
  await expect(page.getByLabel("Label")).toHaveValue("demo key");

  const row = page.locator("tbody tr").filter({ has: page.getByRole("button", { name: "Revoke" }) }).first();
  await row.getByRole("button", { name: "Revoke" }).click();
  await row.getByRole("button", { name: "Keep" }).click();
  await row.getByRole("button", { name: "Revoke" }).click();
  await row.getByRole("button", { name: /now$/ }).click();
  await expect(row.getByRole("alert")).toContainText(DEMO_ANSWER);

  await page.getByLabel("Sensitive scope patterns").fill("hr:*\npay$ments:*");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.locator("#project-settings").getByRole("alert")).toContainText('"pay$ments:*" is not allowed');
  await page.getByLabel("Sensitive scope patterns").fill("hr:*");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.locator("#project-settings").getByRole("alert")).toContainText(DEMO_ANSWER);
});
