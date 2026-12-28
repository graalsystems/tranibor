import { expect, type Page, test } from "@playwright/test";

/**
 * The administration's overview lists each section with its pictogram (owner request of 2026-12-24), on the mock
 * API. A drawing beside a link is clicked as the link is: the link covers its row, so the pictogram and the line
 * under the section's name open the section too. Two tests: each has its own time, and a slow runner says which of
 * the two waited (#3981).
 */
const row = (page: Page, name: string) =>
  page.getByTestId("admin-section").filter({ has: page.getByRole("link", { name, exact: true }) });

test("a section opens from its pictogram", async ({ page }) => {
  await page.goto("/admin");
  const members = row(page, "Members");
  await expect(members.locator("[data-icon-tile] svg")).toBeVisible();
  // The pictogram's tile is the row's first 24 px.
  await members.click({ position: { x: 12, y: 12 } });
  await expect(page).toHaveURL(/\/admin\/members$/);
});

test("a section opens from the line under its name", async ({ page }) => {
  await page.goto("/admin");
  const audit = row(page, "Audit");
  const text = audit.getByText("Who did what, and when");
  await expect(text).toBeVisible();
  const line = await text.boundingBox();
  const box = await audit.boundingBox();
  await audit.click({ position: { x: line!.x - box!.x + 8, y: line!.y - box!.y + line!.height / 2 } });
  await expect(page).toHaveURL(/\/admin\/audit$/);
});
