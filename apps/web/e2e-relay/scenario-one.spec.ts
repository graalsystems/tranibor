import { expect, test, type Page } from "@playwright/test";
import { fitsAPhone, need, PHONE, servedOver, signatures, virtualAuthenticator } from "./phone";

/**
 * Scenario 1, the phone's half (S89-47, ADR 0242): from a 390x844 touch viewport, through the relay and the
 * certificate the installation's edge obtained from the test CA, the owner's phone pairs from the link the
 * computer made, makes a passkey on the relay's name, files a request in the personal space, and approves the
 * brief and then the deliverable of the run the owner's own runner makes on its subscription, each approval
 * confirmed with the passkey (the organisation asks for an authentication under a minute old, and the session
 * is older). The request is not seen done unless the platform says `done`.
 *
 * Run by `tests/relay/test_scenario_one.py`, which owns the relay, the stack, the runner and the canary and
 * hunts the canary afterwards; this file knows none of them but where to point the browser.
 */
test.use(PHONE);

/** What the item waits in, and where the phone's approval takes it. */
const APPROVALS: ReadonlyArray<readonly [string, string]> = [
  ["awaiting_brief_approval", "awaiting_acceptance"],
  ["awaiting_acceptance", "done"],
];

async function stateOf(page: Page, id: string): Promise<string> {
  const answer = await page.request.get(`/api/v1/work-items/${id}`);
  return answer.ok() ? ((await answer.json()) as { state: string }).state : `http ${answer.status()}`;
}

async function waitForState(page: Page, id: string, wanted: string): Promise<void> {
  await expect
    .poll(() => stateOf(page, id), { timeout: 5 * 60_000, intervals: [3_000], message: `the work item reaching ${wanted}` })
    .toBe(wanted);
}

test("a phone files a request, approves its brief and its deliverable with a passkey, and sees it done", async ({ page }) => {
  const host = need("SCENARIO_HOST");
  const issuer = need("SCENARIO_ISSUER");
  const project = need("SCENARIO_PROJECT");
  const title = need("SCENARIO_TITLE");
  const staleMs = Number(need("SCENARIO_STALE_S")) * 1000;
  const authenticator = await virtualAuthenticator(page);

  // 1. The link the computer's QR code carried, opened on the phone: the relay's name, the CA's certificate.
  const response = await page.goto(need("SCENARIO_PAIRING_URL"));
  await servedOver(response, issuer, host);
  await expect(page).toHaveURL(`https://${host}/`);
  const pairedAt = Date.now();
  expect(page.url()).not.toContain("#");

  // 2. A passkey for this phone, on the relay's name.
  await page.goto("/account/passkeys");
  await page.getByLabel("Passkey name").fill("my phone");
  const add = page.getByRole("button", { name: "Add a passkey" });
  await fitsAPhone(page, "/account/passkeys", add, page.getByLabel("Passkey name"));
  await add.click();
  await expect(page.getByRole("status")).toContainText("“my phone” is added");
  const made = await signatures(authenticator);

  // 3. The request, filed from the personal space's board.
  await page.goto(`/p/${project}/board`);
  await page.getByRole("button", { name: "New work item" }).click();
  const drawer = page.getByRole("dialog", { name: "New work item" });
  await drawer.getByLabel("Title", { exact: true }).fill(title);
  await drawer.getByLabel("Description").fill("Two days, twelve people, near Lyon, in May.");
  const filed = page.waitForResponse((r) => r.request().method() === "POST" && /\/work-items$/.test(r.url()));
  await fitsAPhone(page, "the new work item", drawer.getByRole("button", { name: "Create and start" }));
  await drawer.getByRole("button", { name: "Create and start" }).click();
  const item = (await (await filed).json()) as { id: string };
  expect(item.id).toBeTruthy();

  // 4. The runner on its subscription writes the brief; the phone approves it, then the deliverable.
  // The organisation asks for an authentication under a minute old: wait until the pairing's sign-in is older.
  let stepUps = 0;
  for (const [waiting, next] of APPROVALS) {
    await waitForState(page, item.id, waiting);
    await page.goto("/inbox");
    // The inbox is one list and one detail: the ticket's row is chosen, its detail carries the decision.
    await page.getByTestId("inbox-list").getByRole("button", { name: title }).click();
    const entry = page.getByTestId(`waiting-${item.id}`);
    await expect(entry).toContainText(title);
    await fitsAPhone(page, `/inbox (${waiting})`);
    const remaining = pairedAt + staleMs - Date.now();
    if (stepUps === 0 && remaining > 0) await page.waitForTimeout(remaining);
    await entry.getByRole("button", { name: "Approve" }).click();
    // Either the platform asks for the passkey (a stale sign-in), or the decision goes through at once (the
    // passkey's confirmation of the first approval is still fresh).
    const asked = await Promise.race([
      // A timeout here means "not asked", not a failure: the other branch may take minutes (the runner works).
      page.waitForURL(/\/login\?reauth=passkey/, { timeout: 30_000 }).then(
        () => true,
        () => new Promise<boolean>(() => {}),
      ),
      waitForState(page, item.id, next).then(() => false),
    ]);
    if (asked) {
      stepUps += 1;
      await page.getByRole("button", { name: "Confirm with a passkey" }).click();
      await expect(page).not.toHaveURL(/\/login/);
      await page.goto("/inbox");
      await page.getByTestId("inbox-list").getByRole("button", { name: title }).click();
      await page.getByTestId(`waiting-${item.id}`).getByRole("button", { name: "Approve" }).click();
      await waitForState(page, item.id, next);
    }
  }
  expect(stepUps, "the first approval was confirmed with a passkey").toBeGreaterThanOrEqual(1);
  expect(await signatures(authenticator), "the authenticator signed for the approval").toBeGreaterThanOrEqual(made + stepUps);

  // 5. Done, as the phone reads it.
  await page.goto(`/p/${project}/items/${item.id}`);
  await expect(page.getByText(/done/i).first()).toBeVisible();
  await fitsAPhone(page, "the finished work item");
  console.log(`SCENARIO_ITEM=${item.id}`);
});
