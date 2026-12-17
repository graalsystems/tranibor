import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * An operation's approval condition is written as rules and said in words (S56-07, ADR 0250). On the console's mock,
 * which lists what was just saved. `SETTINGS_SHOTS=<dir>` also writes screenshots.
 */
const SHOTS = process.env.SETTINGS_SHOTS;

for (const width of [1280, 360]) {
  test(`a condition is written without any JSON, then read in words, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("/connectors/installed/tracker-onsite");
    const row = page.getByTestId("operation-search_issues").first();
    await row.getByRole("button", { name: "Settings of search_issues" }).click();
    const editor = row.getByTestId(/^condition-editor-/);
    await editor.getByLabel("Argument of rule 1").fill("project");
    await editor.getByLabel("Test of rule 1").selectOption("not_one_of");
    const values = editor.getByLabel("Value of rule 1");
    await values.fill("staging");
    await values.press("Enter");
    await editor.getByRole("button", { name: "Add a rule" }).click();
    await editor.getByLabel("Argument of rule 2").fill("limit");
    await editor.getByLabel("Value of rule 2").fill("1000");
    const audit = await new AxeBuilder({ page }).include('[data-testid^="condition-editor-"]').analyze();
    expect(audit.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if (SHOTS) await row.screenshot({ path: `${SHOTS}/condition-form-${width}.png` });
    await editor.getByRole("button", { name: "Set" }).click();
    await expect(row).toContainText("project is anything but staging");
    await expect(row).toContainText("limit is at least 1000");
    if (SHOTS) await row.screenshot({ path: `${SHOTS}/condition-words-${width}.png` });
  });
}
