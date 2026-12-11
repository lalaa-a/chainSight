import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("a signed-out visit goes to sign-in and comes back after", async ({ page }) => {
  await page.goto("/p/acme-support/permissions?window=30d");
  await expect(page).toHaveURL(/\/login\?next=%2Fp%2Facme-support%2Fpermissions%3Fwindow%3D30d$/);
  await page.getByRole("button", { name: "Use the demo account" }).click();
  await expect(page).toHaveURL(/\/p\/acme-support\/permissions\?window=30d$/);
});

test("a wrong password is refused and the email is kept", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@chainsight.dev");
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "incorrect" })).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue("demo@chainsight.dev");
  await expect(page).toHaveURL(/\/login/);
});

for (const next of ["//example.com", "/\\example.com", "/\t/example.com", "/.//example.com", "/a/..//example.com", "https://example.com"]) {
  test(`next=${JSON.stringify(next)} stays on the dashboard`, async ({ page }) => {
    await signIn(page, next);
    await expect(page).toHaveURL("/");
  });
}

test("sign out asks first, then ends the session", async ({ page }) => {
  await signIn(page, "/p/acme-support/runs");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/p/acme-support/runs");
  await expect(page).toHaveURL(/\/login\?next=/);
});
