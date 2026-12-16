import { expect, type Page } from "@playwright/test";

/**
 * Picks a theme in the account's menu, as a signed-in person does, and waits until the page applies it.
 *
 * Until the API says who is signed in, the top bar shows "Sign in" with a picker of its own, which the
 * account's menu then replaces. A choice made on that first picker races its removal: the radio is gone
 * before the click, or was never hydrated. The account's button exists only once the account is known and
 * React owns the page, so waiting for it settles both.
 */
export async function chooseTheme(page: Page, name: "Dark" | "Light" | "System", applied: "dark" | "light") {
  await page.getByRole("banner").getByRole("button", { name: /^Account of / }).click();
  await page.locator("label", { has: page.getByRole("radio", { name }) }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mode", applied);
}
