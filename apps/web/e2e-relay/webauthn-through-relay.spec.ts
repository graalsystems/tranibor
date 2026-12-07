import { expect, test } from "@playwright/test";
import { need, PHONE, servedOver, signatures, virtualAuthenticator } from "./phone";

/**
 * The phone's browser, through the relay, before any installation is behind it (S89-47): a page served over the
 * certificate the edge obtained from the test CA, on the installation's relay name, in a 390x844 touch
 * viewport, makes a passkey whose RP ID is that name and signs with it. The stub behind the relay serves
 * `/probe` (tests/relay/test_scenario_one.py). This is the browser half of scenario 1 with nothing else in it:
 * if it is red, the full scenario's phone cannot be trusted either.
 */
test.use(PHONE);

test("a passkey is made and used on the relay's name, over the certificate the edge obtained", async ({ page }) => {
  const host = need("SCENARIO_HOST");
  const authenticator = await virtualAuthenticator(page);
  const response = await page.goto("/probe");
  await servedOver(response, need("SCENARIO_ISSUER"), host);
  expect(await page.evaluate(() => window.isSecureContext), "a passkey needs a secure context").toBe(true);
  expect(await page.evaluate(() => window.innerWidth)).toBe(390);

  await page.getByRole("button", { name: "Make a passkey" }).click();
  await expect(page.getByTestId("result")).toHaveText("created");
  const made = await signatures(authenticator);
  await page.getByRole("button", { name: "Use the passkey" }).click();
  await expect(page.getByTestId("result")).toHaveText("asserted");
  expect(await signatures(authenticator), "the authenticator signed once more").toBe(made + 1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
