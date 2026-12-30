import { expect, type Page } from "@playwright/test";

export const API = process.env.CS_LIVE_API ?? "http://localhost:8000";
const EMAIL = process.env.CS_ADMIN_EMAIL ?? "";
const PASSWORD = process.env.CS_ADMIN_PASSWORD ?? "";
export const hasAdmin = Boolean(EMAIL && PASSWORD);

export async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

/** Creates a project from the projects page and ends on its Setup page. */
export async function createProject(page: Page, prefix: string): Promise<string> {
  const slug = `${prefix}-${Date.now().toString(36)}`;
  await page.getByLabel("Name").fill(prefix);
  await page.getByLabel("Slug").fill(slug);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(new RegExp(`/p/${slug}/setup$`));
  return slug;
}

export async function createKey(page: Page, role: "agent" | "tool"): Promise<string> {
  const form = page.locator("form:has(input[name=label])");
  await form.locator("select[name=role]").selectOption(role);
  await form.locator("input[name=label]").fill(`live e2e ${role}`);
  if (role === "tool") await form.locator("input[name=bound_name]").fill("orders-db");
  await form.getByRole("button", { name: "Create key" }).click();
  const shown = page.getByText(new RegExp(`^csk_${role}_[A-Za-z0-9]{20,}$`));
  await expect(shown).toBeVisible();
  return (await shown.textContent())!.trim();
}
