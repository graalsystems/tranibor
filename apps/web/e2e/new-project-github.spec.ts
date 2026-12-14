import { expect, test } from "@playwright/test";

test("a new project picks its repositories on GitHub and is told its source code is connected (S58-25)", async ({ page }) => {
  await page.goto("/projects/new");
  await page.getByLabel(/^Software, from a code repository/).check();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Identifier (slug)").fill("checkout");
  await page.getByRole("button", { name: /^acme\/checkout-web/ }).click();
  await expect(page.getByTestId("repository-chosen")).toContainText("https://github.com/acme/checkout-web.git");
  await page.getByRole("button", { name: "Add a repository" }).click();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/create.png`, fullPage: true });
  await page.getByRole("button", { name: /^acme\/billing-api/ }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByText(/GitHub is connected with the project/)).toBeVisible();
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByTestId("summary")).toContainText("GitHub, connected with the project");
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/summary.png`, fullPage: true });
});
