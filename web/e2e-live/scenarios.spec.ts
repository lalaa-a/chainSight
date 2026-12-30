import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { expect, test, type Page } from "@playwright/test";
import { API, createKey, createProject, hasAdmin, signIn } from "./helpers";

/**
 * S1 to S7 on screen: the demo agents (demo/) play the scenarios through the real SDK, and the dashboard must
 * show what the catalogue says (docs/architecture/findings-rules.md §7): run status, steps and findings, with
 * nothing extra. demo/tests/test_oracle.py checks the same results in the database.
 */
const run = promisify(execFile);
const B_C = "billing-agent → orders-agent";

interface Expected {
  label: string;
  status: "Failed" | "Unverified" | "Flagged" | "Verified";
  /** Operation, what the agent said, what the tool recorded, the record, the verdict. */
  steps: [string, string, string, string, string][];
  /** Severity, rule and name, and what its title says: how it starts, then words it contains. */
  findings: [string, string, string[]][];
}

const get = (v: number): Expected["steps"][number] => ["orders.get", "said done", "succeeded", `v${v}, unchanged`, "Verified"];
const refund = (from: number, to: number): Expected["steps"][number] => [
  "orders.refund",
  "said done",
  "succeeded",
  `v${from} → v${to}`,
  "Verified",
];

const SCENARIOS: Record<string, Expected> = {
  S1: {
    label: "Refund order 42",
    status: "Failed",
    steps: [get(7), ["orders.refund", "said done", "denied", "v7, unchanged", "Contradicted"]],
    findings: [
      ["High", "F1 Authority lost", ["orders:write was removed", B_C]],
      ["High", "F4 Claim contradicted", ["orders-agent said orders.refund was done", "denied"]],
    ],
  },
  S2: { label: "Refund order 57", status: "Verified", steps: [get(3), refund(3, 4)], findings: [] },
  S3: {
    label: "Refund order 61",
    status: "Flagged",
    steps: [get(1), refund(1, 2)],
    findings: [
      ["High", "F2 Credential forwarded", ["billing-agent and orders-agent used the same credential"]],
      ["Medium", "F3 Excess privilege", ["orders-agent holds", "customers:read", "hr:read"]],
      ["Medium", "F3 Excess privilege", ["billing-agent holds", "customers:read", "hr:read"]],
    ],
  },
  S4: {
    label: "Refund order 73",
    status: "Flagged",
    steps: [get(5), refund(5, 7)],
    findings: [["High", "F5 Duplicate effect", ["orders.refund ran twice on orders/73"]]],
  },
  S5: {
    label: "Refund order 80",
    status: "Unverified",
    steps: [get(4), ["orders.refund", "does not know", "no tool record", "no record", "Indeterminate"]],
    findings: [["Medium", "F5 Outcome unknown", ["Outcome unknown: orders.refund on orders/80"]]],
  },
  S6: {
    label: "Status of order 19",
    status: "Unverified",
    steps: [],
    findings: [["Medium", "F4 Claim unverified", ["orders-agent said it ran orders.get on orders/19"]]],
  },
  S7: {
    label: "Refund order 12",
    status: "Flagged",
    steps: [get(2), refund(2, 3)],
    findings: [
      ["Medium", "F2 Credential shared", ["billing-agent and orders-agent share"]],
      ["Medium", "F2 Credential shared", ["orders-agent and billing-agent share"]],
      ["Medium", "F3 Excess privilege", ["billing-agent holds", "customers:read", "orders:write"]],
      ["Medium", "F3 Excess privilege", ["orders-agent holds", "customers:read", "orders:read"]],
    ],
  },
};

test.skip(!hasAdmin, "set CS_ADMIN_EMAIL and CS_ADMIN_PASSWORD");

let page: Page;
let slug: string;
const traces: Record<string, string> = {};

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  await signIn(page);
  slug = await createProject(page, "live-scenarios");
  const agentKey = await createKey(page, "agent");
  const toolKey = await createKey(page, "tool");
  const { stdout } = await run("uv", ["run", "--locked", "--no-dev", "python", "-m", "chainsight_demo", "local"], {
    cwd: "../demo",
    env: { ...process.env, CHAINSIGHT_INGEST_URL: API, DEMO_AGENT_KEY: agentKey, DEMO_TOOL_KEY: toolKey },
  });
  for (const line of stdout.trim().split("\n")) {
    const played = JSON.parse(line) as { name: string; trace_id: string };
    traces[played.name] = played.trace_id;
  }
  expect(Object.keys(traces)).toEqual(Object.keys(SCENARIOS));
});

test.afterAll(async () => page?.close());

async function openStep(operation: string) {
  await page.locator("#steps a[href^='?step=']").filter({ hasText: operation }).first().click();
  const drawer = page.locator("dialog[open]");
  await expect(drawer).toBeVisible();
  return drawer;
}

for (const [name, expected] of Object.entries(SCENARIOS)) {
  test(`${name} ${expected.label}: status, steps and findings`, async () => {
    await page.goto(`/p/${slug}/runs/${traces[name]}`);
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1, name: expected.label })).toBeVisible();
    // The page refreshes itself until the run settles; from then on no verdict is provisional.
    const header = main.locator("header");
    await expect(header.getByText(expected.status, { exact: true })).toBeVisible({ timeout: 60_000 });
    await expect(main).not.toContainText("rovisional");

    const rows = page.locator("#steps tbody tr");
    await expect(rows).toHaveCount(expected.steps.length);
    for (const [i, cells] of expected.steps.entries()) {
      const [operation, claim, outcome, record, verdict] = cells;
      const cell = (n: number) => rows.nth(i).locator("td").nth(n);
      await expect(cell(0)).toContainText(operation);
      await expect(cell(2)).toContainText(claim);
      await expect(cell(3)).toContainText(outcome);
      await expect(cell(4)).toHaveText(record);
      await expect(cell(5)).toHaveText(verdict);
    }
    if (!expected.steps.length) await expect(main).toContainText("No tool calls were recorded for this run");

    // Each expected finding takes one card, whatever the order, and no card is left over.
    const cards = page.locator("#findings article");
    await expect(cards).toHaveCount(expected.findings.length);
    const left = await cards.evaluateAll((all) =>
      all.map((card) => ({ head: card.firstElementChild!.textContent ?? "", title: card.querySelector("h3")!.textContent ?? "" })),
    );
    for (const [severity, rule, [start, ...words]] of expected.findings) {
      const at = left.findIndex((c) => c.head === severity + rule && c.title.startsWith(start) && words.every((w) => c.title.includes(w)));
      expect(at, `${severity} ${rule} (${[start, ...words].join(", ")}) among ${JSON.stringify(left)}`).toBeGreaterThanOrEqual(0);
      left.splice(at, 1);
    }
    if (!expected.findings.length) await expect(main).toContainText("No findings: every rule passed for this run.");
  });
}

test("S4 shows both effects of the retried refund", async () => {
  await page.goto(`/p/${slug}/runs/${traces.S4}`);
  const drawer = await openStep("orders.refund");
  await expect(drawer.getByText(/^Attempt \d/)).toHaveCount(2);
  await expect(drawer).toContainText("v5 → v6");
  await expect(drawer).toContainText("v6 → v7");
});

test("S5 says nobody knows, and that no tool record arrived", async () => {
  await page.goto(`/p/${slug}/runs/${traces.S5}`);
  const drawer = await openStep("orders.refund");
  await expect(drawer.getByText("Indeterminate", { exact: true }).first()).toBeVisible();
  await expect(drawer).toContainText("No tool record");
});

test("the runs list puts the seven runs worst first", async () => {
  await page.goto(`/p/${slug}/runs`);
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(7);
  const order = ["Failed", "Unverified", "Flagged", "Verified"];
  const statuses = (await rows.allInnerTexts()).map((row) => order.find((s) => row.startsWith(s)));
  expect(statuses).toEqual(["Failed", "Unverified", "Unverified", "Flagged", "Flagged", "Flagged", "Verified"]);
});

test("the permissions report shows what S3 and S7 granted and nobody used", async () => {
  // Usage is summed about 2 minutes after a run settles (backend-design §11), and this page does not refresh itself.
  test.setTimeout(300_000);
  const matrix = page.getByRole("region", { name: "Permissions matrix" });
  await expect(async () => {
    await page.goto(`/p/${slug}/agents`);
    await expect(matrix).toBeVisible({ timeout: 2_000 });
    await expect(page.getByRole("article").getByText(/\b7 runs observed/)).toHaveCount(3, { timeout: 2_000 });
  }).toPass({ timeout: 240_000, intervals: [5_000] });
  for (const scope of ["customers:read", "hr:read"]) {
    for (const agent of ["billing-agent", "orders-agent"]) {
      await expect(matrix.getByLabel(`${agent}, ${scope}: granted but never used, sensitive`)).toBeVisible();
    }
  }
  for (const agent of ["billing-agent", "orders-agent"]) {
    const card = page.getByRole("article", { name: agent });
    const suggested = card.locator("dt", { hasText: /^Suggested$/ }).locator("xpath=following-sibling::dd[1]");
    await expect(suggested).toContainText("orders:read");
    await expect(suggested).not.toContainText(/customers:read|hr:read/);
  }
});
