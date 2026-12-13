import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

const runs = "/p/acme-support/runs";

for (const height of [600, 1440]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test.describe(`${height}px, ${colorScheme}`, () => {
      test.use({ viewport: { width: 1280, height }, colorScheme });

      test("the card fits its rows and scrolls only when capped", async ({ page }) => {
        await signIn(page, runs);
        const region = page.getByRole("region", { name: "Runs table" });
        const rows = region.locator("tbody tr");
        for (const [status, count] of [
          ["All", 13], ["Unverified", 2], ["Verified", 6], ["Failed", 1], ["Flagged", 3], ["Running", 1],
        ] as const) {
          await page.getByRole("tab", { name: `${status} ${count}`, exact: true }).click();
          await expect(rows).toHaveCount(count);
          const size = await region.evaluate((el) => {
            const table = el.querySelector("table")!;
            const header = table.querySelector("th")!;
            el.scrollTop = 0;
            const headerTop = header.getBoundingClientRect().top;
            el.scrollTop = el.scrollHeight;
            return {
              table: table.getBoundingClientRect().height,
              inner: el.clientHeight,
              wrapper: el.getBoundingClientRect().height,
              card: el.parentElement!.getBoundingClientRect().height,
              scroll: el.scrollTop,
              headerMoved: Math.abs(header.getBoundingClientRect().top - headerTop),
              pageOverflow: document.documentElement.scrollHeight - innerHeight,
            };
          });
          expect(size.pageOverflow).toBe(0);
          expect(size.card - size.wrapper).toBeLessThanOrEqual(2);
          expect(size.inner).toBeLessThanOrEqual(Math.ceil(size.table));
          expect(size.headerMoved).toBeLessThanOrEqual(1);
          if (count === 13 && height === 600) expect(size.scroll).toBeGreaterThan(0);
          if (height === 1440 && count <= 6) expect(size.scroll).toBe(0);
        }
        await page.getByRole("searchbox", { name: "Search", exact: true }).fill("no-such-run");
        const empty = page.getByText("No runs match these filters", { exact: true });
        await expect(empty).toBeVisible();
        const emptyHeight = await empty.evaluate((el) => el.parentElement!.offsetHeight);
        expect(emptyHeight).toBeLessThan(160);
        await expect(region).toHaveCount(0);
      });
    });
  }
}

test("a narrow screen scrolls wide columns inside the card", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, runs);
  const layout = await page.getByRole("region", { name: "Runs table" }).evaluate((el) => {
    el.scrollLeft = 100;
    return { scroll: el.scrollLeft, pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  expect(layout.scroll).toBeGreaterThan(0);
  expect(layout.pageOverflow).toBeLessThanOrEqual(0);
});
