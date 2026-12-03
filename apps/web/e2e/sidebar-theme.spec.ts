import { expect, test } from "@playwright/test";

/**
 * The tiles menu follows the organisation's theme (S91-31, ADR 0259): its panel, rows and tiles
 * take their radii from the scale a theme sets, so a square theme squares the menu, and a long
 * product name is cut instead of running under the "new" button.
 */
const radii = (page: import("@playwright/test").Page) =>
  page.evaluate(() => {
    const radius = (el: Element | null) => (el ? getComputedStyle(el).borderTopLeftRadius : null);
    const nav = document.querySelector("aside nav");
    return {
      panel: radius(document.querySelector("[data-sidebar-panel]")),
      row: radius(nav?.querySelector("a.relative") ?? null),
      tile: radius(nav?.querySelector("a.relative span") ?? null),
    };
  });

test.use({ viewport: { width: 1280, height: 800 } });

test("the default theme keeps the rounded tiles menu", async ({ page }) => {
  await page.goto("/p/billing-api/board");
  expect(await radii(page)).toEqual({ panel: "14px", row: "9px", tile: "7px" });
});

test("a square theme squares the panel, the rows and the tiles, and the long name is cut", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "tranibor_org", value: "square-co", url: baseURL ?? "http://127.0.0.1:3000" }]);
  await page.goto("/p/billing-api/board");
  expect(await radii(page)).toEqual({ panel: "0px", row: "0px", tile: "0px" });
  const name = page.locator("aside [data-sidebar-panel] [title='Square Agentic Platform Company']");
  const plus = page.getByRole("link", { name: "Create an agent" }).first();
  const [n, p] = [await name.boundingBox(), await plus.boundingBox()];
  expect(n!.x + n!.width).toBeLessThanOrEqual(p!.x);
});

test("a theme that sets only colours keeps the default shapes", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "tranibor_org", value: "acme-labs", url: baseURL ?? "http://127.0.0.1:3000" }]);
  await page.goto("/p/billing-api/board");
  expect(await radii(page)).toEqual({ panel: "14px", row: "9px", tile: "7px" });
});
