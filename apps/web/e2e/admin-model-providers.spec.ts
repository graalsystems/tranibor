import { expect, test } from "@playwright/test";

/**
 * Models > Providers (S91-23, ADR 0258), on the mock API: add a provider, type its key (write-only),
 * test it, remove it. A host the organisation has not opened is refused with a way to open it. Set
 * `PROVIDERS_SHOTS` to a directory to write the light and dark screenshots.
 */
test("a provider is added, keyed, tested and removed", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/models/providers");
  await expect(page.getByTestId("provider-openrouter")).toContainText("OpenRouter");
  await expect(page.getByTestId("status-openrouter")).toHaveText("Working");
  await expect(page.getByTestId("providers-platform")).toContainText("Platform gateway");

  const add = page.getByTestId("providers-organisation").getByTestId("add-provider");
  await add.getByLabel("Name", { exact: true }).fill("openrouter-eu");
  await add.getByRole("button", { name: "Add the provider" }).click();
  const row = page.getByTestId("provider-openrouter-eu");
  await expect(row.getByTestId("status-openrouter-eu")).toHaveText("No key");
  await expect(row.getByTestId("key-openrouter-eu")).toHaveText("not set");

  await row.getByLabel("Key").fill("sk-or-v1-secret");
  await row.getByRole("button", { name: "Save key" }).click();
  await expect(row.getByTestId("key-openrouter-eu")).toContainText("set ");
  // Write-only: the field is empty again and the key is nowhere on the page.
  await expect(row.getByLabel("Replace the key")).toHaveValue("");
  await expect(page.locator("body")).not.toContainText("sk-or-v1-secret");

  await row.getByRole("button", { name: "Test", exact: true }).click();
  await expect(row.getByRole("status")).toContainText("ok:");
  await expect(row.getByTestId("status-openrouter-eu")).toHaveText("Working");

  if (process.env.PROVIDERS_SHOTS) {
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme });
      await page.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme);
      await page.waitForTimeout(500); // the colours transition (200 ms)
      await page.screenshot({ path: `${process.env.PROVIDERS_SHOTS}/providers-${theme}.png`, fullPage: true });
    }
  }

  await row.getByRole("button", { name: "Remove", exact: true }).click();
  await row.getByRole("button", { name: "Remove the provider" }).click();
  await expect(page.getByTestId("provider-openrouter-eu")).toHaveCount(0);
});

test("a gateway whose host is not open says where to open it", async ({ page }) => {
  await page.goto("/admin/models/providers");
  const add = page.getByTestId("providers-organisation").getByTestId("add-provider");
  await add.getByLabel("Kind").selectOption("litellm");
  await add.getByLabel("Name", { exact: true }).fill("gateway-eu");
  await add.getByLabel("Base URL").fill("https://llm.example.test");
  await add.getByRole("button", { name: "Add the provider" }).click();
  await expect(page.getByRole("link", { name: "Open it in Network" })).toBeVisible();
  await expect(page.getByTestId("provider-gateway-eu")).toHaveCount(0);
});
