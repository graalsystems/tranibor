import { expect, test } from "@playwright/test";
import { chooseTheme } from "./choose-theme";
import { bodyBackground, DEFAULT_PRIMARY, DEFAULTS, painted, rgb } from "./graal-colours";

/**
 * The console's theme (ADR 0043): dark by default, light or the system's at will, and the choice
 * applies BEFORE the first paint — the head script sets it, not React.
 */

// The design system's page colour, as painted: its dark and light `background` (`@graalsystems/tokens`).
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

// A page whose stylesheet did not load or compile (an `@import` of `@graalsystems/*` that Tailwind could not resolve,
// a CSS chunk that 404s) is white, with no layout. These assertions fail on it, whatever the cause: they read
// what the browser computed, not the markup.
test("the stylesheet applies: a laid-out sidebar, the design system's primary and its font", async ({ page }) => {
  const stylesheets: number[] = [];
  page.on("response", (response) => {
    if (/\.css(\?.*)?$/.test(response.url())) stylesheets.push(response.status());
  });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-mode", "dark");
  expect(stylesheets.length).toBeGreaterThan(0);
  expect(stylesheets.every((status) => status === 200)).toBe(true);
  expect(await background(page)).toBe(rgb(DEFAULTS.dark.background!));
  const sidebar = await page.locator("[data-sidebar-panel]").boundingBox();
  expect(sidebar?.width).toBeGreaterThan(150);
  const primary = await page.evaluate(() => {
    const probe = document.createElement("div");
    probe.className = "bg-primary";
    document.body.append(probe);
    const colour = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return colour;
  });
  expect(await painted(page, primary)).toBe(await painted(page, DEFAULT_PRIMARY));
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/Geist/);
});
