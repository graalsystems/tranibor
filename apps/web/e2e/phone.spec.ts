import { expect, test, type CDPSession, type Locator, type Page } from "@playwright/test";

/**
 * The console on a phone, through the relay (ADR 0242 §4, S89-46), on the demo build and a 390x844 touch
 * viewport: pair from the link the computer's QR code carried, create a passkey, find a decision waiting in the
 * inbox, approve it, be sent to confirm with the passkey (the API's `step_up_required` naming the relay's passkey
 * re-authentication), come back, approve, and see the item done. Every page of the way fits the width, and each
 * gesture is a target of at least 44 px.
 *
 * What it proves is the console's half, on the demo's simulated relay door: the API's rules (a pairing exchanged
 * once, a passkey verified, a stale approval refused) are `apps/api/tests/`'s. The authenticator is Chromium's
 * virtual one, answering as a phone's screen lock would. WebAuthn refuses an IP address as RP ID, so the pages
 * are opened on `localhost`, a secure context.
 */
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

const CODE = "dGhlLXBob25lLXBhaXJpbmctY29kZS0wMDAwMDAwMDA";

type Write = { method: string; path: string; body: Record<string, unknown> | null };

async function writes(page: Page, pattern: RegExp): Promise<Write[]> {
  const all = await page.evaluate(() => (window as unknown as { __mockWrites?: Write[] }).__mockWrites ?? []);
  return all.filter((write) => pattern.test(write.path));
}

async function virtualAuthenticator(page: Page): Promise<CDPSession> {
  const client = await page.context().newCDPSession(page);
  await client.send("WebAuthn.enable");
  await client.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return client;
}

/** The page does not scroll sideways, and none of `targets` is a target under 44 px. */
async function fitsAPhone(page: Page, where: string, ...targets: Locator[]): Promise<void> {
  await page.waitForLoadState("networkidle");
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width, `${where} scrolls sideways`).toBeLessThanOrEqual(390);
  for (const target of targets) {
    await expect(target, `${where}: a target is missing`).toBeVisible();
    const box = await target.boundingBox();
    expect(box?.height ?? 0, `${where}: ${await target.innerText().catch(() => "a target")} is under 44 px`).toBeGreaterThanOrEqual(44);
    expect(box?.width ?? 0, `${where}: a target is under 44 px wide`).toBeGreaterThanOrEqual(44);
  }
}

test("a phone pairs, makes a passkey, and approves a decision after a passkey step-up", async ({ page, baseURL }) => {
  await virtualAuthenticator(page);
  const phone = new URL(baseURL ?? "http://127.0.0.1:3000");
  phone.hostname = "localhost";
  const at = (path: string) => new URL(path, phone).toString();

  // 1. The link the computer's QR code carried: the code is posted once and leaves the address bar.
  // The page leaves for the home page at once: what the demo received is kept as it goes.
  await page.addInitScript(() =>
    window.addEventListener("pagehide", () => {
      const sent = (window as unknown as { __mockWrites?: unknown[] }).__mockWrites;
      if (sent?.length) sessionStorage.setItem("pairing-writes", JSON.stringify(sent));
    }),
  );
  await page.goto(at(`/pair#${CODE}`));
  // `/` is the Ask home since S63-104 (it redirects to `/ask`): the phone lands there, on a page that rendered.
  await expect(page).toHaveURL(at("/ask"));
  await expect(page.locator("html#__next_error__")).toHaveCount(0);
  const sent = JSON.parse((await page.evaluate(() => sessionStorage.getItem("pairing-writes"))) ?? "[]") as Write[];
  expect(sent.filter((write) => write.path === "/auth/device/session")).toEqual([
    { method: "POST", path: "/auth/device/session", body: { code: CODE } },
  ]);
  await page.goto(at("/pair"));
  await expect(page.getByText(/needs the link the computer/)).toBeVisible();
  await fitsAPhone(page, "/pair");

  // 2. A passkey for this phone.
  await page.goto(at("/account/passkeys"));
  await page.getByLabel("Passkey name").fill("my phone");
  const add = page.getByRole("button", { name: "Add a passkey" });
  await fitsAPhone(page, "/account/passkeys", add, page.getByLabel("Passkey name"));
  await add.click();
  await expect(page.getByRole("status")).toContainText("“my phone” is added");
  await fitsAPhone(page, "/account/passkeys (added)", page.getByTestId("passkey").getByRole("button", { name: "Remove" }));

  // 3. A decision waits in the inbox (a client navigation from here on keeps the demo's state).
  await page.goto(at("/inbox"));
  // The inbox is one list and one detail: the action's row is chosen, then its detail leads to its page.
  const row = page.getByTestId("inbox-list").getByRole("button", { name: /Order Léa's laptop/ });
  await fitsAPhone(page, "/inbox", row);
  await row.click();
  const action = page.getByTestId("action-act-poste").getByRole("link", { name: /Order Léa's laptop/ });
  await fitsAPhone(page, "/inbox (the action chosen)", action);
  await action.click();
  await expect(page).toHaveURL(/\/p\/billing-api\/actions\/act-poste$/);
  const approve = page.getByRole("button", { name: "Approve" });
  await fitsAPhone(page, "the action", approve, page.getByRole("button", { name: "Reject" }), page.getByLabel("Reason to reject"));

  // 4. Approving asks for a recent authentication: the relay's way is the passkey, then back to the same page.
  await approve.click();
  await expect(page).toHaveURL(/\/login\?reauth=passkey&next=%2Fp%2Fbilling-api%2Factions%2Fact-poste$/);
  const confirm = page.getByRole("button", { name: "Confirm with a passkey" });
  await fitsAPhone(page, "/login?reauth=passkey", confirm);
  await confirm.click();
  await expect(page).toHaveURL(/\/p\/billing-api\/actions\/act-poste$/);

  // 5. Fresh now: the approval goes through, and the item is no longer waiting.
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByTestId("decisions")).toContainText("approve by");
  await expect(page.getByTestId("decision")).toHaveCount(0);
  const [decision] = await writes(page, /\/actions\/act-poste\/decision$/);
  expect(decision?.body).toMatchObject({ decision: "approve" });
  await fitsAPhone(page, "the decided action");
  // A client navigation, the demo keeping its state in the page: the menu's Inbox.
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  await navigation.getByRole("button", { name: "Menu" }).click();
  await navigation.getByRole("link", { name: /^Inbox/ }).click();
  await expect(page).toHaveURL(/\/inbox$/);
  await expect(page.getByText("Reading…")).toHaveCount(0);
  await expect(page.getByText("Order Léa's laptop")).toHaveCount(0);
  await fitsAPhone(page, "/inbox (decided)");
});
