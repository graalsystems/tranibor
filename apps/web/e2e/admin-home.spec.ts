import { expect, test } from "@playwright/test";

/**
 * The administration's overview lists each section with its pictogram (owner request of 2026-12-24), on the mock
 * API. A drawing beside a link is clicked as the link is: the link covers its row, so the pictogram and the line
 * under the section's name open the section too.
 */
test("a section opens from its pictogram and from the line under its name", async ({ page }) => {
  await page.goto("/admin");
  const row = (name: string) =>
    page.getByTestId("admin-section").filter({ has: page.getByRole("link", { name, exact: true }) });

  const members = row("Members");
  await expect(members.locator("[data-icon-tile] svg")).toBeVisible();
  // The pictogram's tile is the row's first 24 px.
  await members.click({ position: { x: 12, y: 12 } });
  await expect(page).toHaveURL(/\/admin\/members$/);

  await page.goto("/admin");
  const audit = row("Audit");
  const line = await audit.getByText("Who did what, and when").boundingBox();
  const box = await audit.boundingBox();
  await audit.click({ position: { x: line!.x - box!.x + 8, y: line!.y - box!.y + line!.height / 2 } });
  await expect(page).toHaveURL(/\/admin\/audit$/);
});
