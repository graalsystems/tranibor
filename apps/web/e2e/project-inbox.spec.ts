import { expect, test } from "@playwright/test";

/** S39-04: a project's Inbox entry stays in the project and lists only what waits there. */

test("the project's sidebar Inbox opens the project's inbox, without another project's budget alert", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/p/checkout-web/board");
  const bar = page.getByRole("complementary", { name: "Sidebar" });
  await bar.getByRole("link", { name: "Inbox" }).click();
  await expect(page).toHaveURL(/\/p\/checkout-web\/inbox$/);
  // Read, then nothing of billing-api's: its budget alert is not this project's.
  await expect(page.getByTestId("inbox-summary")).toBeVisible();
  await expect(page.getByText("Reading…")).toHaveCount(0);
  await expect(page.getByTestId("entry-budget:ba1")).toHaveCount(0);
  await expect(page.getByText(/Project billing-api/)).toHaveCount(0);
  await expect(bar.getByTestId("project-switcher")).toBeVisible();
});

test("the organisation's inbox can be narrowed to a project", async ({ page }) => {
  await page.goto("/inbox?project=billing-api");
  await page.getByTestId("need-acknowledge").click();
  const list = page.getByTestId("inbox-list");
  await expect(list.getByText(/Project billing-api: 80 %/)).toBeVisible();
  await expect(list.getByText(/^Agent /)).toHaveCount(0);
});
