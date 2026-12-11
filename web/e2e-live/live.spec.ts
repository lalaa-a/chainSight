import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import { promisify } from "node:util";
import { expect, test, type Page } from "@playwright/test";

/**
 * The setup journey and the S1 run against the real API (testing-strategy §9, live column): sign in, create a
 * project and its keys in the dashboard, send S1 through ingest with those keys, and read the settled run.
 */
const API = process.env.CS_LIVE_API ?? "http://localhost:8000";
const EMAIL = process.env.CS_ADMIN_EMAIL ?? "";
const PASSWORD = process.env.CS_ADMIN_PASSWORD ?? "";
const run = promisify(execFile);

test.skip(!EMAIL || !PASSWORD, "set CS_ADMIN_EMAIL and CS_ADMIN_PASSWORD");

async function createKey(page: Page, role: "agent" | "tool"): Promise<string> {
  const form = page.locator("form:has(input[name=label])");
  await form.locator("select[name=role]").selectOption(role);
  await form.locator("input[name=label]").fill(`live e2e ${role}`);
  if (role === "tool") await form.locator("input[name=bound_name]").fill("orders-db");
  await form.getByRole("button", { name: "Create key" }).click();
  const shown = page.getByText(new RegExp(`^csk_${role}_[A-Za-z0-9]{20,}$`));
  await expect(shown).toBeVisible();
  return (await shown.textContent())!.trim();
}

test("create a project and keys, send S1, read the settled run", async ({ page }) => {
  const slug = `live-e2e-${Date.now().toString(36)}`;

  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).not.toHaveURL(/\/login/);

  await page.getByLabel("Name").fill("Live e2e");
  await page.getByLabel("Slug").fill(slug);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(new RegExp(`/p/${slug}/setup$`));

  const agentKey = await createKey(page, "agent");
  const toolKey = await createKey(page, "tool");

  // The keys work against ingest: post S1 with the refund left denied.
  const { stdout } = await run(
    "uv",
    ["run", "python", "scripts/send_scenarios.py", "--api", API, "--agent-key", agentKey, "--tool-key", toolKey, "S1-denied"],
    { cwd: "../server" },
  );
  const { trace_id: traceId } = JSON.parse(stdout.trim().split("\n").at(-1)!) as { trace_id: string };

  // Setup fills in as events arrive (it refreshes itself until an agent and a tool are seen).
  await expect(page.getByText("orders-db", { exact: true }).first()).toBeVisible({ timeout: 30_000 });

  // The run settles after the project's settle window; the run page refreshes itself until then.
  await page.goto(`/p/${slug}/runs/${traceId}`);
  await expect(page.getByRole("main").getByText("Failed", { exact: true }).first()).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("main")).not.toContainText("provisional");

  await page.locator("a[aria-label*='Hop from billing-agent to orders-agent']").click();
  const hop = page.locator("dialog[open]");
  await expect(hop).toBeVisible();
  const fact = (name: string) => hop.locator("dt", { hasText: new RegExp(`^${name}$`) }).locator("xpath=following-sibling::dd[1]");
  await expect(fact("Requested")).toContainText("orders:write");
  await expect(fact("Granted")).toContainText("orders:read");
  await expect(fact("Granted")).not.toContainText("orders:write");
  await page.keyboard.press("Escape");

  await page.locator("#steps a[href^='?step=']").filter({ hasText: "orders.refund" }).first().click();
  await expect(page.locator("dialog[open]")).toContainText("Claimed done, verified denied, record unchanged.");
  await page.keyboard.press("Escape");

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Export evidence (JSON)" }).click();
  const bundle = JSON.parse(await readFile(await (await download).path(), "utf8"));
  expect(JSON.stringify(bundle)).toContain(traceId);
});
