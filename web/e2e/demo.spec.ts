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

  const row = page.locator("tbody tr").filter({ has: page.getByRole("button", { name: "Revoke", exact: true }) }).first();
  const revoke = row.getByRole("button", { name: "Revoke", exact: true });
  const rowBefore = await row.boundingBox();
  await revoke.click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByRole("heading")).toContainText(/^Revoke .+\?$/);
  await expect(dialog).toContainText("This can't be undone");
  await expect(dialog).toContainText("Key prefix:");
  await expect(dialog.getByRole("button", { name: "Keep" })).toBeFocused();
  await expect(row.getByRole("button", { name: "Revoke", exact: true })).toHaveCount(1);
  expect(await row.boundingBox()).toEqual(rowBefore);

  let revokeRequests = 0;
  await page.route("**/p/acme-support/settings", async (route) => {
    if (route.request().method() === "POST" && route.request().headers()["next-action"]) {
      revokeRequests += 1;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    await route.continue();
  });
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "Revoke now" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("button", { name: "Revoking…" })).toBeDisabled();
  await expect(dialog.getByRole("button", { name: "Keep" })).toBeDisabled();
  await expect(dialog.getByRole("alert")).toContainText(DEMO_ANSWER);
  await expect(dialog).toBeVisible();
  expect(revokeRequests).toBe(1);
  await dialog.getByRole("button", { name: "Keep" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(revoke).toBeFocused();

  await revoke.click();
  await page.mouse.click(4, 4);
  await expect(dialog).not.toBeVisible();
  await expect(revoke).toBeFocused();

  await revoke.click();
  await dialog.locator("form").evaluate((form) => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  await expect.poll(() => revokeRequests).toBe(2);
  await expect(dialog.getByRole("button", { name: "Revoking…" })).toBeDisabled();
  await expect(dialog.getByRole("alert")).toContainText(DEMO_ANSWER);
  expect(revokeRequests).toBe(2);
  await dialog.getByRole("button", { name: "Keep" }).click();

  await page.getByLabel("Sensitive scope patterns").fill("hr:*\npay$ments:*");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.locator("#project-settings").getByRole("alert")).toContainText('"pay$ments:*" is not allowed');
  await page.getByLabel("Sensitive scope patterns").fill("hr:*");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.locator("#project-settings").getByRole("alert")).toContainText(DEMO_ANSWER);
});
