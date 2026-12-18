import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * A project's triggers and start rules are read in words and written in forms (S56-06): no configuration is typed.
 * On the console's mock, which lists what was just saved. `SETTINGS_SHOTS=<dir>` also writes screenshots.
 */
const SHOTS = process.env.SETTINGS_SHOTS;

test("a trigger is added from an example of the other tool's message, then listed in words", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.goto("/p/dev/settings/connections");
  const card = page.getByTestId("triggers");
  await expect(card).toContainText("No trigger");
  if (SHOTS) await card.screenshot({ path: `${SHOTS}/triggers-empty.png` });

  await card.getByRole("button", { name: "Add a trigger" }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByLabel("Name").fill("error alert");
  await drawer.getByText("Start from an example").click();
  await drawer
    .getByLabel("A message of the other tool")
    .fill('{"id": "4f1c", "title": "Division by zero", "level": "error", "url": "https://errors.example.com/4f1c"}');
  await drawer.getByLabel("Work item title").first().fill("Fix:");
  await drawer.getByLabel("Insert a value in: Work item title").selectOption("/title");
  await expect(drawer).toContainText("With the example: Fix: Division by zero");
  await drawer.getByLabel("One work item per").click();
  await drawer.getByRole("option", { name: "/id 4f1c" }).click();
  await drawer.getByText("every call opens a work item").click();
  await drawer.getByRole("button", { name: "Add a condition" }).click();
  await drawer.getByLabel("The value at").fill("/level");
  await drawer.getByLabel("is one of").fill("error,fatal,");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trigger-form.png` });
  const audit = await new AxeBuilder({ page }).include("dialog[open]").analyze();
  expect(audit.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  await drawer.getByRole("button", { name: "Save the trigger" }).click();

  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByTestId("trigger-error-alert")).toContainText(
    "Opens “Fix: {/title}” · One work item per /id · Only if /level is error or fatal",
  );
  await page.getByTestId("trigger-error-alert").getByText("Try it").click();
  await expect(page.getByTestId("trigger-error-alert").getByLabel("/level")).toBeVisible();

  const rules = page.getByTestId("start-rules");
  await rules.getByRole("button", { name: "Add a rule" }).click();
  await page.getByRole("dialog").getByLabel("Ticket type").fill("Incident");
  await page.getByRole("dialog").getByLabel("In one of these states").fill("New,");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/rule-form.png` });
  await page.getByRole("dialog").getByRole("button", { name: "Save the rule" }).click();
  await expect(rules).toContainText("Starts a ticket: type Incident and state New");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/triggers-full.png`, fullPage: true });
});

test("the list, a token just created and the form fit a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/p/billing-api/settings/connections");
  // With the token shown, whose copy button has its own tip.
  await page.getByRole("button", { name: "Create the token" }).click();
  await expect(page.getByTestId("trigger-token-incident")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole("button", { name: "Edit incident" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByLabel("Work item title").first()).toHaveValue("{/number} — {/short_description}");
  expect(await drawer.evaluate((d) => d.scrollWidth - d.clientWidth)).toBeLessThanOrEqual(0);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trigger-form-360.png` });
});
