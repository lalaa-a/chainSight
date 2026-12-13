import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

const routes = [
  "/p/acme-support/runs",
  "/p/acme-support/agents",
  "/p/acme-support/setup",
  "/p/acme-support/settings",
];

for (const width of [1440, 1024, 390]) {
  test.describe(`Shared page heading at ${width}px`, () => {
    test.use({ viewport: { width, height: 900 } });

    test("all tabs align and Runs filters reserve their space", async ({ page }) => {
      await signIn(page, routes[0]);
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        const headings: Array<{
          x: number;
          y: number;
          fontSize: string;
          fontWeight: string;
          lineHeight: string;
          color: string;
        }> = [];
        for (const route of routes) {
          await page.goto(route);
          const heading = page.getByRole("heading", { level: 1 });
          await expect(heading).toBeVisible();
          headings.push(
            await heading.evaluate((element) => {
              const rect = element.getBoundingClientRect();
              const style = getComputedStyle(element);
              return {
                x: rect.x,
                y: rect.y,
                fontSize: style.fontSize,
                fontWeight: style.fontWeight,
                lineHeight: style.lineHeight,
                color: style.color,
              };
            }),
          );
        }
        expect(headings.every((heading) => JSON.stringify(heading) === JSON.stringify(headings[0]))).toBe(true);

        await page.goto(routes[0]);
        const subtitle = page.locator("main header p");
        await expect(subtitle).toHaveText("Open a run to see where authority changed and what the tool actually recorded.");
        const subtitleLayout = await subtitle.evaluate((element) => {
          const range = document.createRange();
          range.selectNodeContents(element);
          return {
            lines: range.getClientRects().length,
            height: element.getBoundingClientRect().height,
          };
        });
        if (width === 1440) expect(subtitleLayout.lines).toBe(1);
        if (width === 390) {
          expect(subtitleLayout.lines).toBeLessThanOrEqual(2);
          expect(subtitleLayout.height).toBeLessThanOrEqual(40);
        }

        const resultCount = page.locator(".runs-view > p[aria-live=polite]");
        const clear = page.getByRole("button", { name: "Clear filters" });
        const initialCountBox = await resultCount.boundingBox();
        const initialClearBox = await clear.boundingBox();
        await expect(clear).toBeDisabled();
        await page.getByRole("combobox", { name: "Finding" }).selectOption("authority_lost");
        await expect(clear).toBeEnabled();
        await expect(page).toHaveURL(/finding=authority_lost/);
        expect(await resultCount.boundingBox()).toEqual(initialCountBox);
        expect(await clear.boundingBox()).toEqual(initialClearBox);
        await clear.click();
        await expect(clear).toBeDisabled();
        expect(await resultCount.boundingBox()).toEqual(initialCountBox);
        expect(await clear.boundingBox()).toEqual(initialClearBox);

        await page.goto(routes[3]);
        await page.getByRole("button", { name: "Revoke", exact: true }).first().click();
        const dialog = page.getByRole("alertdialog");
        await expect(dialog).toBeVisible();
        const dialogBox = await dialog.boundingBox();
        expect(dialogBox).not.toBeNull();
        expect(dialogBox!.x).toBeGreaterThanOrEqual(0);
        expect(dialogBox!.x + dialogBox!.width).toBeLessThanOrEqual(width);
        await expect(dialog.getByRole("button", { name: "Keep" })).toBeFocused();
        await page.keyboard.press("Escape");
        await expect(dialog).not.toBeVisible();
      }
    });
  });
}
