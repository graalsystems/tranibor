import { expect, test } from "@playwright/test";

/** S40-09c: the connector catalogue, by family, with icons and the caller's gestures (ADR 0074). */

test("sidebar to Connector types, a family with its icon, and Declare lands on the form with the type chosen", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/projects");
  await page.getByRole("navigation").getByRole("link", { name: "Connectors" }).first().click();
  await page.getByRole("navigation", { name: "Connectors" }).getByRole("link", { name: "Connector types" }).click();
  await expect(page).toHaveURL(/\/connectors\/types$/);
  await expect(page.getByRole("heading", { name: "Connector types", level: 1 })).toBeVisible();

  const sourceCode = page.getByTestId("family-Source code");
  await expect(sourceCode.getByRole("heading", { name: "Source code", level: 2 })).toBeVisible();
  const github = page.getByTestId("entry-scm-github");
  await expect(github.locator('[data-icon="brand:github"]')).toBeVisible();
  await expect(github).toContainText("Configured in billing-api");

  await page.getByTestId("entry-identity-entra").getByRole("link", { name: "Declare" }).click();
  // Adding a connector is a page of its own (OR-1204-22).
  await expect(page).toHaveURL(/\/connectors\/installed\/new\?type=identity\/entra$/);
});
