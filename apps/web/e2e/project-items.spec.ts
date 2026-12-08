// SPDX-License-Identifier: Apache-2.0
import { expect, test } from "@playwright/test";

/**
 * A project's work items as a list (OR-1204A-project-items, ADR 0265): reached from the board, searchable,
 * each row opening its work item; filing one has its own page.
 */
test("the board leads to the work items list, which finds a work item and opens it", async ({ page }) => {
  await page.goto("/p/billing-api/board");
  await page.getByRole("link", { name: "List", exact: true }).click();
  await expect(page).toHaveURL(/\/p\/billing-api\/items$/);
  const table = page.getByRole("table", { name: "Work items" });
  await expect(table.getByRole("row").nth(1)).toBeVisible();
  const first = table.getByRole("row").nth(1).getByRole("link").first();
  const key = (await first.textContent())?.trim() ?? "";
  await page.getByRole("searchbox", { name: "Search" }).fill(key);
  await expect(table.getByRole("row")).toHaveCount(2);
  await first.click();
  await expect(page).toHaveURL(/\/p\/billing-api\/items\/[^/]+$/);
});

test("New work item opens its own page, with the board's form", async ({ page }) => {
  await page.goto("/p/billing-api/items");
  await page.getByRole("link", { name: "New work item" }).click();
  await expect(page).toHaveURL(/\/p\/billing-api\/items\/new$/);
  await expect(page.getByLabel("Title")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("New work item");
});

test("the list leads to the project's runs, each opening its run", async ({ page }) => {
  await page.goto("/p/billing-api/items");
  await page.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/p\/billing-api\/runs$/);
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("row")).toHaveCount(4);
  await table.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(page).toHaveURL(/\/p\/billing-api\/runs\/r3$/);
});
