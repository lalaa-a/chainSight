import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * The proposal's journey on the sample data, one test per step (testing-strategy §9, fixture column).
 * Fixture runs: S1 "Refund order 42", S3 "Refund order 61", S4 "Refund order 73", S5 "Refund order 80",
 * L1 "Refund order 90" (running), R44 "Status of order 44" (telemetry gap).
 */
const RUNS = "/p/acme-support/runs";

test.beforeEach(async ({ page }) => signIn(page));

async function openRun(page: Page, label: string) {
  await page.goto(RUNS);
  await page.getByRole("link", { name: label, exact: true }).first().click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{32}$/);
  await expect(page.getByText("Trace id", { exact: true })).toBeVisible();
}

async function openStep(page: Page, operation: string) {
  await page.locator("#steps a[href^='?step=']").filter({ hasText: operation }).first().click();
  const drawer = page.locator("dialog[open]");
  await expect(drawer).toBeVisible();
  return drawer;
}

test("1 runs list: worst status first, running before verified", async ({ page }) => {
  await page.goto(RUNS);
  const order = ["Failed", "Unverified", "Flagged", "Running", "Verified"];
  const statuses = (await page.locator("tbody tr").allInnerTexts()).map((row) => order.find((s) => row.startsWith(s)));
  expect(statuses).not.toContain(undefined);
  const ranks = statuses.map((s) => order.indexOf(s!));
  expect(ranks).toEqual([...ranks].sort((a, b) => a - b));
  expect(new Set(statuses)).toEqual(new Set(order));
});

test("2 run chain: S1 says where authority was lost and marks that handoff", async ({ page }) => {
  await openRun(page, "Refund order 42");
  const main = page.getByRole("main");
  await expect(main.getByText("Failed", { exact: true }).first()).toBeVisible();
  await expect(main).toContainText("orders:write was removed at billing-agent → orders-agent, so orders-db denied the refund.");
  // The handoff that lost authority is the one the map links as "removed, still needed".
  await expect(page.locator("a[aria-label*='Hop from billing-agent to orders-agent']")).toHaveAttribute(
    "aria-label",
    /orders:write was still needed downstream/,
  );
});

test("3 hop detail: S1 exchange requested orders:write, granted openid orders:read", async ({ page }) => {
  await openRun(page, "Refund order 42");
  await page.locator("a[aria-label*='Hop from billing-agent to orders-agent']").click();
  const drawer = page.locator("dialog[open]");
  await expect(drawer).toBeVisible();
  await expect(page).toHaveURL(/\?hop=/);
  await expect(drawer).toContainText("Token exchange (RFC 8693)");
  const fact = (name: string) => drawer.locator("dt", { hasText: new RegExp(`^${name}$`) }).locator("xpath=following-sibling::dd[1]");
  await expect(fact("Requested")).toContainText("orders:read");
  await expect(fact("Requested")).toContainText("orders:write");
  await expect(fact("Granted")).toContainText("openid");
  await expect(fact("Granted")).toContainText("orders:read");
  await expect(fact("Granted")).not.toContainText("orders:write"); // the S1 bug: write was not granted
  await expect(drawer.getByText("exchanged", { exact: true }).first()).toBeVisible();
});

test("4 verification: S1 refund claimed done, verified denied, record unchanged", async ({ page }) => {
  await openRun(page, "Refund order 42");
  const drawer = await openStep(page, "orders.refund");
  await expect(drawer).toContainText("Claimed done, verified denied, record unchanged.");
  await expect(drawer).toContainText("Contradicted");
  await expect(drawer).toContainText("v7, unchanged");
});

test("4 verification: S4 shows both effects of the retried refund", async ({ page }) => {
  await openRun(page, "Refund order 73");
  const drawer = await openStep(page, "orders.refund");
  await expect(drawer.getByText(/^Attempt \d/)).toHaveCount(2);
});

test("4 verification: S5 is indeterminate", async ({ page }) => {
  await openRun(page, "Refund order 80");
  const drawer = await openStep(page, "orders.refund");
  await expect(drawer.getByText("Indeterminate", { exact: true }).first()).toBeVisible();
});

test("4 verification: a running run shows no verdict as final", async ({ page }) => {
  await openRun(page, "Refund order 90");
  const row = page.locator("#steps tbody tr").first();
  await expect(row).toContainText("Verified, provisional");
  await expect(row).not.toContainText("by the tool record"); // the claim badge shows no verdict yet
  const drawer = await openStep(page, "orders.get");
  await expect(drawer).toContainText("Verified, provisional");
});

test("5 permissions: granted, used, never used and suggested per agent", async ({ page }) => {
  await page.goto("/p/acme-support/agents");
  const main = page.getByRole("main");
  await expect(main).toContainText("billing-agent");
  await expect(main).toContainText("Never used");
  await expect(main).toContainText("Suggested");
  await expect(main).toContainText("Excess privilege: billing-agent holds customers:read and hr:read and has never used them");
  const download = page.waitForEvent("download");
  await main.getByRole("button", { name: "Export report (JSON)" }).click();
  const report = JSON.parse(await readFile(await (await download).path(), "utf8"));
  expect(report.agents.map((a: { agent: string }) => a.agent)).toContain("billing-agent");
});

test("5 export: the evidence file of a run downloads as JSON", async ({ page }) => {
  await openRun(page, "Refund order 42");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export evidence (JSON)" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^chainsight-[0-9a-f]{32}\.json$/);
  const bundle = JSON.parse(await readFile(await file.path(), "utf8"));
  expect(bundle.sha256).toMatch(/^[0-9a-f]{64}$/);
  await expect(page.getByText(`SHA-256 ${bundle.sha256.slice(0, 12)}…`)).toBeVisible();
});

test("edge: a filter with no match says so", async ({ page }) => {
  await page.goto(`${RUNS}?q=no-such-run-anywhere`);
  await expect(page.getByText("No runs match these filters")).toBeVisible();
});

test("edge: dropped events are surfaced on the run", async ({ page }) => {
  await openRun(page, "Status of order 44");
  await expect(page.getByRole("main")).toContainText("Some events were dropped (orders-db: 3).");
});

for (const section of ["runs", "agents", "setup", "settings"]) {
  test(`edge: an unknown project is a not-found page, not an error (${section})`, async ({ page }) => {
    await page.goto(`/p/no-such-project/${section}`);
    await expect(page.getByRole("heading", { name: "Not found" })).toBeVisible();
    await page.getByRole("link", { name: "Go to projects" }).click();
    await expect(page).toHaveURL("/");
  });
}

test("edge: an unknown run is a not-found page with a way back", async ({ page }) => {
  await page.goto(`${RUNS}/${"f".repeat(32)}`);
  await expect(page.getByRole("heading", { name: "No run with this trace id" })).toBeVisible();
  await page.getByRole("link", { name: "Back to runs" }).click();
  await expect(page).toHaveURL(RUNS);
});
