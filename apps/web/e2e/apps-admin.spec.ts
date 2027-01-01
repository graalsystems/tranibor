// SPDX-License-Identifier: Apache-2.0
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/** Administration › Apps (S112-34) on a phone and on a desk, in demo mode: axe, and nothing wider than the screen. */
const PAGES = [
  { path: "/admin/apps", ready: "North workshop" },
  { path: "/admin/apps/new", ready: "Create the customer" },
  { path: "/admin/apps/customers/south-workshop", ready: "Remove this customer" },
  { path: "/admin/apps/updates", ready: "Waiting for you" },
];

for (const width of [390, 1280]) {
  test.describe(`apps at ${width} px`, () => {
    test.use({ viewport: { width, height: 844 } });
    for (const { path, ready } of PAGES) {
      test(path, async ({ page }) => {
        await page.goto(path);
        await expect(page.getByRole("main").getByText(ready).first()).toBeVisible();
        await page.waitForLoadState("networkidle");
        const found = await new AxeBuilder({ page }).analyze();
        expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      });
    }
  });
}
