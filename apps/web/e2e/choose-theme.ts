import { expect, type Page } from "@playwright/test";

/**
 * Picks a theme in the menu once React has hydrated the picker, and waits until the page applies it.
 *
 * A click that lands before hydration checks the bare radio and reaches no handler; React then hydrates
 * over a radio already checked, and every later `check()` is a no-op: the page never hears the choice.
 * Under load (the whole suite on a busy runner) the first click often lands that early, so the picker's
 * input is awaited until React owns it (its fiber is attached to the node).
 */
export async function chooseTheme(page: Page, name: "Dark" | "Light" | "System", applied: "dark" | "light") {
  const radio = page.getByRole("radio", { name });
  await expect
    .poll(() => radio.evaluate((input) => Object.keys(input).some((key) => key.startsWith("__reactFiber"))), {
      timeout: 15_000,
    })
    .toBe(true);
  await radio.check({ force: true });
  await expect(page.locator("html")).toHaveAttribute("data-theme", applied);
}
