import { expect, test } from "@playwright/test";

/**
 * Trains exist only when a workflow of the project has a `via: release_train` transition (S30-07,
 * plan item 17). The HR project of the demo (`joiners-leavers` template) has none: no trains tab, no
 * "Trains in flight". Billing API ships software through the train: both show.
 */
test("the joiners-leavers project shows no trains tab; the software delivery one does", async ({ page }) => {
  await page.goto("/p/people-ops");
  const tabs = page.getByRole("navigation", { name: "Main navigation" });
  await expect(tabs.getByRole("link", { name: "Board" })).toBeVisible();
  await expect(tabs.getByRole("link", { name: "Trains" })).toHaveCount(0);
  await expect(page.getByText("Active tickets")).toBeVisible();
  await expect(page.getByText("Trains in flight")).toHaveCount(0);

  await page.goto("/p/billing-api");
  await expect(tabs.getByRole("link", { name: "Trains" })).toBeVisible();
  await expect(page.getByText("Trains in flight")).toBeVisible();
});

test("the project list counts trains only for the projects that have some", async ({ page }) => {
  await page.goto("/projects");
  // The list is a table (ADR 0265): a "Trains in flight" column, "—" for a project without trains.
  const projects = page.getByTestId("projects");
  await expect(page.getByTestId("project-people-ops")).toBeVisible();
  const column = await projects.getByRole("columnheader").allTextContents();
  const at = column.indexOf("Trains in flight");
  expect(at).toBeGreaterThan(0);
  await expect(page.getByTestId("project-people-ops").getByRole("cell").nth(at)).toHaveText("—");
  await expect(page.getByTestId("project-billing-api").getByRole("cell").nth(at)).toHaveText(/^\d+$/);
});
