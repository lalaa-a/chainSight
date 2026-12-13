import { expect, test, type Locator, type Page } from "@playwright/test";
import { signIn } from "./helpers";

const runs = "/p/acme-support/runs";

async function checkDrawer(page: Page, target: Locator) {
  await expect(page.getByRole("dialog")).toBeInViewport();
  await expect(page.getByRole("button", { name: "Close details" })).toBeInViewport();
  await expect(target).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).search).toBe(await target.getAttribute("href"));
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

for (const width of [1440, 1024, 390]) {
  test.describe(`Run detail at ${width}px`, () => {
    test.use({ viewport: { width, height: 900 }, hasTouch: width === 390 });
    test("verdict colors, map targets and visible drawers", async ({ page }) => {
      test.setTimeout(120_000);
      await signIn(page, runs);
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        for (const [name, color] of [
          ["Refund order 66", "--ok-bg"], ["Refund order 80", "--warn-bg"], ["Refund order 42", "--bad-bg"],
        ]) {
          await page.goto(runs);
          await page.getByRole("link", { name, exact: true }).click();
          const verdict = page.getByText("Evidence:", { exact: true }).locator("xpath=ancestor::div[1]");
          await expect(verdict).toContainText("Claim:");
          expect(await verdict.evaluate((el, token) => {
            const probe = document.createElement("span");
            probe.style.backgroundColor = `var(${token})`;
            el.append(probe);
            const matches = getComputedStyle(el).backgroundColor === getComputedStyle(probe).backgroundColor;
            probe.remove();
            return matches;
          }, color)).toBe(true);
          await expect(page.getByRole("button", { name: "Copy trace id" })).toHaveAttribute("title", "Copy trace id");
        }
      }

      const figure = page.locator("#authority figure");
      const legend = figure.locator("summary");
      await legend.click();
      await expect(figure.getByText("held, never used", { exact: true })).toBeVisible();
      await legend.click();
      const targets = figure.locator("svg a[role=button]");
      const count = await targets.count();
      expect(count).toBeGreaterThan(3);
      await legend.focus();
      for (let i = 0; i < count; i++) {
        const target = targets.nth(i);
        await page.keyboard.press("Tab");
        await expect(target).toBeFocused();
        for (const key of ["Enter", "Space"]) {
          await target.press(key);
          await checkDrawer(page, target);
        }
        const surfaces = [target.locator(":scope > .map-hit")];
        if (await target.locator(".map-chip").count()) surfaces.push(target.locator(".map-chip rect"));
        for (const surface of surfaces) {
          const point = { position: { x: 9, y: 9 } };
          if (width === 390) {
            await surface.tap(point);
          } else {
            await surface.hover(point);
            if (await target.locator(".map-preview").count()) {
              await expect(target.locator(".map-preview")).toHaveCSS("opacity", "1");
            }
            await surface.click(point);
          }
          await checkDrawer(page, target);
        }
        await target.focus();
      }

      if (width === 1440) {
        await page.goto(runs);
        await page.getByRole("link", { name: "Refund order 42", exact: true }).click();
        const hop = page.locator('a[aria-label*="Hop from support-agent to billing-agent"]');
        await hop.hover();
        await expect(page.locator("#authority .map-hop[data-tooltip=true] .map-preview")).toHaveCSS("opacity", "1");
        const hoverGeometry = await page.evaluate(() => {
          const svg = document.querySelector("#authority figure > div > svg")!;
          const highlight = svg.querySelector<SVGRectElement>("rect.map-highlight")!;
          const chip = svg.querySelector<SVGRectElement>("a[href^='?hop='] .map-chip rect")!;
          const tooltip = svg.querySelector<SVGGraphicsElement>("a[href^='?hop='] foreignObject")!;
          const boxOf = (element: SVGGraphicsElement) => {
            const { x, y, width, height } = element.getBBox();
            return { x, y, width, height };
          };
          const headers = [...svg.querySelectorAll("text")].filter((text) => text.textContent?.startsWith("uses "));
          const laneBottom = Math.max(...[...svg.querySelectorAll("line.stroke-rule-2")].map((line) => Number(line.getAttribute("y1"))));
          const highlights = [...svg.querySelectorAll<SVGRectElement>("rect.map-highlight")].map((rect) => rect.getBBox());
          return {
            highlight: boxOf(highlight),
            chip: boxOf(chip),
            tooltip: boxOf(tooltip),
            headerBottom: Math.max(...headers.map((header) => {
              const box = header.getBBox();
              return box.y + box.height;
            })),
            laneBottom,
            nonOverlapping: highlights.every((a, i) => highlights.slice(i + 1).every((b) =>
              a.x + a.width <= b.x || b.x + b.width <= a.x
            )),
            fillOpacity: getComputedStyle(highlight).fillOpacity,
            strokeOpacity: getComputedStyle(highlight).strokeOpacity,
          };
        });
        expect(hoverGeometry.highlight.y).toBeGreaterThanOrEqual(hoverGeometry.headerBottom + 8);
        expect(hoverGeometry.highlight.y + hoverGeometry.highlight.height).toBe(hoverGeometry.chip.y + hoverGeometry.chip.height + 4);
        expect(hoverGeometry.tooltip.y).toBe(hoverGeometry.chip.y + hoverGeometry.chip.height + 8);
        expect(hoverGeometry.tooltip.y).toBeGreaterThan(hoverGeometry.laneBottom);
        expect(hoverGeometry.nonOverlapping).toBe(true);
        expect(hoverGeometry.fillOpacity).toBe("0.07");
        expect(hoverGeometry.strokeOpacity).toBe("0");
        const map = page.locator("#authority figure > div > svg");
        await map.screenshot({ path: test.info().outputPath("support-billing-hover.png") });
        await hop.click();
        await expect(hop).toHaveAttribute("aria-pressed", "true");
        const selectedHighlight = page.locator("#authority rect.map-highlight").first();
        await expect(selectedHighlight).toHaveAttribute("data-selected", "true");
        await expect(selectedHighlight).toHaveCSS("fill-opacity", "0.12");
        await expect(selectedHighlight).toHaveCSS("stroke-width", "1.5px");
        await map.screenshot({ path: test.info().outputPath("support-billing-selected.png") });

        for (const name of ["Refund order 66", "Refund order 80", "Refund order 42"]) {
          await page.goto(runs);
          await page.getByRole("link", { name, exact: true }).click();
          const hops = page.locator("#authority svg a[role=button]").filter({ has: page.locator(".map-chip") });
          const highlights = page.locator("#authority svg rect.map-highlight");
          const hopCount = await hops.count();
          expect(await highlights.count()).toBe(hopCount);
          for (let i = 0; i < hopCount; i++) {
            const hop = hops.nth(i);
            const highlight = highlights.nth(i);
            await hop.hover();
            await expect(highlight).toHaveAttribute("data-active", "true");
            await expect(hop.locator(".map-preview")).toHaveCSS("opacity", "1");
            const bounds = await page.evaluate((index) => {
              const svg = document.querySelector("#authority figure > div > svg")!;
              const rects = svg.querySelectorAll<SVGRectElement>("rect.map-highlight");
              const highlight = rects[index];
              const hop = [...svg.querySelectorAll<SVGAElement>("a[role=button]")]
                .filter((link) => link.querySelector(".map-chip"))[index];
              const chip = hop.querySelector<SVGRectElement>(".map-chip rect")!;
              const tooltip = hop.querySelector<SVGGraphicsElement>(".map-preview")!;
              const boxOf = (element: SVGGraphicsElement) => {
                const { x, y, width, height } = element.getBBox();
                return { x, y, width, height };
              };
              const headerBottom = Math.max(...[...svg.querySelectorAll("text")]
                .filter((text) => text.textContent?.startsWith("uses "))
                .map((text) => {
                  const box = text.getBBox();
                  return box.y + box.height;
                }));
              const laneBottom = Math.max(...[...svg.querySelectorAll("line.stroke-rule-2")]
                .map((line) => Number(line.getAttribute("y1"))));
              const allHighlights = [...rects].map((rect) => rect.getBBox());
              return {
                highlight: boxOf(highlight),
                chip: boxOf(chip),
                tooltip: boxOf(tooltip),
                headerBottom,
                laneBottom,
                nonOverlapping: allHighlights.every((a, i) => allHighlights.slice(i + 1).every((b) =>
                  a.x + a.width <= b.x || b.x + b.width <= a.x
                )),
              };
            }, i);
            expect(bounds.highlight.y).toBeGreaterThanOrEqual(bounds.headerBottom + 8);
            expect(bounds.highlight.y + bounds.highlight.height).toBe(bounds.chip.y + bounds.chip.height + 4);
            expect(bounds.tooltip.y).toBe(bounds.chip.y + bounds.chip.height + 8);
            expect(bounds.tooltip.y).toBeGreaterThan(bounds.laneBottom);
            expect(bounds.nonOverlapping).toBe(true);
          }
        }
      }
    });
  });
}
