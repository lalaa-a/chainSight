import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * Automated WCAG 2.1 AA pass on each screen, in both themes (ui-spec §9). Axe finds about a third of
 * accessibility problems; the keyboard walk-through in ui-spec §9 stays a manual check.
 */
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function expectNoViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  const summary = violations.map(
    (v) =>
      `${v.id} (${v.impact}): ${v.help}\n  ` +
      v.nodes.slice(0, 5).map((n) => `${n.target.join(" ")} ${n.any[0]?.message ?? ""}`).join("\n  "),
  );
  expect(summary, summary.join("\n")).toEqual([]);
}

/** The drawer slides and fades in; colours sampled mid-fade read as low contrast. */
async function drawerOpen(page: Page) {
  const dialog = page.locator("dialog[open]");
  await expect(dialog).toBeVisible();
  await dialog.evaluate((d) =>
    Promise.all(
      d
        .getAnimations({ subtree: true })
        .filter((a) => a.effect?.getTiming().iterations !== Infinity) // a live dot pulses forever
        .map((a) => a.finished),
    ),
  );
}

async function firstRun(page: Page): Promise<string> {
  await page.goto("/p/acme-support/runs");
  const href = await page.locator("tbody a[href^='/p/acme-support/runs/']").first().getAttribute("href");
  return href!;
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`${scheme} theme`, () => {
    test.use({ colorScheme: scheme });

    test("sign-in", async ({ page }) => {
      await page.goto("/login");
      await expectNoViolations(page);
    });

    test.describe("signed in", () => {
      test.beforeEach(async ({ page }) => signIn(page));

      for (const path of ["/", "/p/acme-support/runs", "/p/acme-support/agents", "/p/acme-support/setup",
                          "/p/acme-support/settings", "/p/no-such-project/runs"]) { // prettier-ignore
        test(`page ${path}`, async ({ page }) => {
          await page.goto(path);
          await expectNoViolations(page);
        });
      }

      test("sign-out confirmation", async ({ page }) => {
        await page.getByRole("button", { name: "Sign out", exact: true }).click();
        await drawerOpen(page);
        await expectNoViolations(page);
        await page.getByRole("button", { name: "Cancel" }).click();
        await expect(page.getByRole("dialog")).not.toBeVisible();
      });

      // Running (pending and provisional badges), indeterminate, telemetry gap.
      for (const label of ["Refund order 90", "Refund order 80", "Status of order 44"]) {
        test(`run "${label}" with its first step open`, async ({ page }) => {
          await page.goto("/p/acme-support/runs");
          await page.getByRole("link", { name: label, exact: true }).first().click();
          await expect(page.getByText("Trace id", { exact: true })).toBeVisible();
          await expectNoViolations(page);
          await page.locator("#steps a[href^='?step=']").first().click();
          await drawerOpen(page);
          await expectNoViolations(page);
        });
      }

      test("run, with a step drawer and a hop drawer open", async ({ page }) => {
        await page.goto(await firstRun(page));
        await expectNoViolations(page);

        await page.locator("#steps a[href^='?step=']").first().click();
        await drawerOpen(page);
        await expectNoViolations(page);
        await page.keyboard.press("Escape");

        const hop = page.locator("a[href^='?hop=']").first();
        await hop.click();
        await drawerOpen(page);
        await expectNoViolations(page);
      });
    });
  });
}
