import { expect, test, type Page } from "@playwright/test";
import { DEFAULT_PRIMARY, DEFAULTS, painted, rgb } from "./graal-colours";

/**
 * The Enterprise appearance page, on the demo build (S91-31b): the preview shows the default theme and the
 * organisation's side by side, and the "use this theme" switch decides which one the console wears. The
 * edition is not loaded by this run, so the mock serves the section as the edition does
 * (`src/mocks/theme-switch.ts`); the API side is proved in the edition's own tests.
 *
 * The organisation's theme is the sample `square-co`: radius 0, primary #1a1a1a. The default is the design
 * system's look (`@graalsystems/tokens`): a 14 px sidebar panel and the primary of its dark mode.
 */
test.use({ viewport: { width: 1280, height: 900 } });

const shell = async (page: Page) => ({
  panel: await page.evaluate(() => getComputedStyle(document.querySelector("[data-sidebar-panel]")!).borderTopLeftRadius),
  // The former alias of the console's action colour, as the compat layer of `@graalsystems/tailwind` serves it.
  accent: await painted(page, await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--tranibor-accent"))),
});

const radius = (page: Page, testId: string) =>
  page.getByTestId(testId).evaluate((el) => getComputedStyle(el.querySelector("[data-sidebar-preview]")!).borderTopLeftRadius);

test("the preview shows both themes, and the switch decides which one the console wears", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "tranibor_org", value: "square-co", url: baseURL ?? "http://127.0.0.1:3000" }]);
  await page.goto("/admin/x/ee-apparence");
  const section = page.getByTestId("admin-section-ee-apparence");

  // The organisation's theme is on: square, and the preview says which one is in use.
  expect(await shell(page)).toEqual({ panel: "0px", accent: "rgb(26, 26, 26)" });
  await expect(section.getByTestId("theme-preview-organisation").getByText("In use", { exact: true })).toBeVisible();
  await expect(section.getByTestId("theme-preview-default").getByText("Not in use")).toBeVisible();
  // Each mock is drawn from its own tokens, in light and in dark.
  expect(await radius(page, "theme-preview-default")).toBe("14px");
  expect(await radius(page, "theme-preview-organisation")).toBe("0px");
  await expect(section.getByTestId("theme-preview-default-dark")).toHaveCSS("background-color", rgb(DEFAULTS.dark.background!));
  await expect(section.getByTestId("theme-preview-default-light")).toHaveCSS("background-color", rgb(DEFAULTS.light.background!));
  await expect(section.getByTestId("theme-preview-organisation-light")).toHaveCSS("border-top-left-radius", "0px");

  // Switch off, save: the preview follows, and the next screen is drawn with the default tokens.
  const use = section.getByLabel("use this theme");
  await use.uncheck();
  await section.getByRole("button", { name: "Save" }).click();
  await expect(section.getByRole("status")).toHaveText("Saved");
  await expect(section.getByTestId("theme-preview-default").getByText("In use", { exact: true })).toBeVisible();
  await page.reload();
  await expect(section.getByLabel("use this theme")).not.toBeChecked();
  expect(await shell(page)).toEqual({ panel: "14px", accent: await painted(page, DEFAULT_PRIMARY) });

  // Switch back on: the organisation's tokens again, nothing was lost.
  await section.getByLabel("use this theme").check();
  await section.getByRole("button", { name: "Save" }).click();
  // The earlier "Saved" may still be on screen: wait for the preview, which follows the write.
  await expect(section.getByTestId("theme-preview-organisation").getByText("In use", { exact: true })).toBeVisible();
  await page.reload();
  await expect(section.getByLabel("use this theme")).toBeChecked();
  expect(await shell(page)).toEqual({ panel: "0px", accent: "rgb(26, 26, 26)" });
  await expect(section.getByTestId("theme-preview-organisation").getByText("In use", { exact: true })).toBeVisible();
});
