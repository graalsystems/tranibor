import { expect, test } from "@playwright/test";

/**
 * Accept in advance (ADR 0404), on the mock API: a maintainer agrees once to the work items they are offered, reads
 * which project admits less before they do, and ends the agreement at once.
 */
test("a maintainer accepts in advance the work items offered to them, then ends it", async ({ page }) => {
  await page.goto("/account");
  const card = page.locator("#standing-acceptance");
  await expect(card.getByText("Checkout web admits less: only what you opened.")).toBeVisible();

  await card.getByLabel("Where").fill("billing");
  await page.getByRole("option", { name: /billing-api/i }).click();
  await expect(card.getByText(/admits less/)).toHaveCount(0);

  const give = card.getByRole("button", { name: "I accept in advance" });
  await card.getByLabel("Open work items at most").fill("51");
  await expect(card.getByText("A whole number, from 1 to 50.")).toBeVisible();
  await expect(give).toBeDisabled();
  await card.getByLabel("Open work items at most").fill("5");
  await card.getByLabel("For how many days").fill("30");
  await give.click();
  await expect(card.getByText("Agreement given.")).toBeVisible();
  const agreement = card.getByRole("listitem").filter({ hasText: "Billing API" });
  await expect(agreement).toContainText("5 open at most");
  await expect(agreement).toContainText(/until /);
  if (process.env.SHOTS) await card.screenshot({ path: `${process.env.SHOTS}/standing-acceptance.png` });

  const asked = await page.evaluate(
    () =>
      ((window as unknown as { __mockWrites?: { method: string; path: string; body: unknown }[] }).__mockWrites ?? [])
        .filter((w) => w.method === "POST" && w.path.startsWith("/me/standing-acceptances"))
        .at(-1)?.body,
  );
  expect(asked).toEqual({ project: "billing-api", openers: "maintainers", max_open: 5, days: 30 });

  await agreement.getByRole("button", { name: "End it" }).click();
  await card.getByRole("button", { name: "End it now" }).click();
  await expect(card.getByRole("listitem")).toHaveCount(0);
});
