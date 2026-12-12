import { expect, test } from "@playwright/test";
import { chooseTheme } from "./choose-theme";
import { bodyBackground, DEFAULTS, rgb } from "./graal-colours";

/**
 * The console's theme (ADR 0043): dark by default, light or the system's at will, and the choice
 * applies BEFORE the first paint — the head script sets it, not React.
 */

// The design system's page colour, as painted: its dark and light `background` (`@graal/tokens`).
const background = bodyBackground;

test("dark by default, in Geist, monospace kept for code", async ({ page }) => {
  await page.goto("/projects");
  await expect(page.locator("html")).toHaveAttribute("data-mode", "dark");
  // The design system's cold near-black (`background`, dark).
  expect(await background(page)).toBe(rgb(DEFAULTS.dark.background!));
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/Geist/);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).not.toMatch(/JetBrains/);
});

test("the chosen light theme survives a reload, and applies without the application's JavaScript", async ({
  page,
}) => {
  await page.goto("/projects");
  await chooseTheme(page, "Light", "light");
  expect(await background(page)).toBe(rgb(DEFAULTS.light.background!));

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "light");

  // Without the application's scripts, only the head script runs: it is the one that sets the theme.
  await page.route(/\/_next\/static\/.*\.js(\?.*)?$/, (route) => route.abort());
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "light");
  expect(await background(page)).toBe(rgb(DEFAULTS.light.background!));
});

test("\"system\" follows the system's mode", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/projects");
  await chooseTheme(page, "System", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-mode", "light");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "light");
});
