import { expect, test } from "@playwright/test";

/**
 * The organisation's settings on /admin/settings (S40-24), on the mock API: the display name is changed, saved with
 * exactly what changed, and the console shows it back after leaving the page and returning.
 */
test("an organisation is renamed from the administration's settings", async ({ page }) => {
  await page.goto("/admin/settings");
  const name = page.getByLabel("Display name");
  await expect(name).toHaveValue("Northwind");
  await name.fill("Globex");
  await page.getByLabel("Currency").selectOption("USD");
  await page.getByRole("button", { name: "Save the settings" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();

  const writes = await page.evaluate(
    () => (window as unknown as { __mockWrites?: { method: string; path: string; body: unknown }[] }).__mockWrites ?? [],
  );
  const patch = writes.filter((w) => w.method === "PATCH" && /\/orgs\/[^/]+$/.test(w.path)).at(-1)!;
  expect(patch.body).toEqual({ name: "Globex", currency: "USD" });

  await page.getByRole("link", { name: "All of acme" }).click();
  await page.getByRole("link", { name: "Admin", exact: true }).first().click();
  await page.getByTestId("admin-sections").getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByLabel("Display name")).toHaveValue("Globex");
});
