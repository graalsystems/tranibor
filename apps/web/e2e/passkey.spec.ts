import { expect, test, type CDPSession, type Page } from "@playwright/test";

/**
 * A passkey made by a real browser's WebAuthn (ADR 0242 §4, S89-14), on the demo build: Chromium's virtual
 * authenticator (the DevTools protocol's `WebAuthn` domain) answers `navigator.credentials.create` with a
 * resident, user-verified credential, as a phone's screen lock would. The demo simulates the relay door: its
 * options name the page's own host as RP ID, and it keeps what the page posts without verifying it (the API's
 * verification is `apps/api/tests/test_passkeys.py`'s). What this proves is the console's half: the options are
 * turned into what WebAuthn takes, the browser's credential into the JSON the API verifies, and the list follows.
 *
 * WebAuthn refuses an IP address as RP ID, so the page is opened on `localhost`, a secure context, rather than
 * on the configured `127.0.0.1`.
 */
type Write = { method: string; path: string; body: Record<string, unknown> | null };

async function writes(page: Page, pattern: RegExp): Promise<Write[]> {
  const all = await page.evaluate(() => (window as unknown as { __mockWrites?: Write[] }).__mockWrites ?? []);
  return all.filter((write) => pattern.test(write.path));
}

async function virtualAuthenticator(page: Page): Promise<{ client: CDPSession; authenticatorId: string }> {
  const client = await page.context().newCDPSession(page);
  await client.send("WebAuthn.enable");
  const { authenticatorId } = await client.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return { client, authenticatorId };
}

test("the browser's authenticator makes a passkey for the page's host, and the page lists then removes it", async ({
  page,
  baseURL,
}) => {
  const { client, authenticatorId } = await virtualAuthenticator(page);
  const local = new URL(baseURL ?? "http://127.0.0.1:3000");
  local.hostname = "localhost";
  await page.goto(new URL("/account/passkeys", local).toString());

  await expect(page.getByText("No passkey yet.")).toBeVisible();
  await page.getByLabel("Passkey name").fill("my laptop");
  await page.getByRole("button", { name: "Add a passkey" }).click();
  await expect(page.getByRole("status")).toContainText("“my laptop” is added");
  await expect(page.getByTestId("passkey")).toContainText("my laptop");

  // The authenticator holds one resident credential, for the host the options named.
  const { credentials } = await client.send("WebAuthn.getCredentials", { authenticatorId });
  expect(credentials).toHaveLength(1);
  expect(credentials[0]?.rpId).toBe("localhost");
  expect(credentials[0]?.isResidentCredential).toBe(true);

  // What the page posted is WebAuthn's JSON of that credential: base64url, with its attestation object.
  const [registration] = await writes(page, /^\/me\/passkeys$/);
  const credential = registration?.body?.credential as {
    id: string;
    rawId: string;
    type: string;
    response: { clientDataJSON: string; attestationObject: string };
  };
  expect(registration?.body?.name).toBe("my laptop");
  expect(credential.type).toBe("public-key");
  expect(credential.rawId).toBe(credential.id);
  expect(credential.rawId).toMatch(/^[A-Za-z0-9_-]+$/);
  const clientData = JSON.parse(
    Buffer.from(credential.response.clientDataJSON, "base64url").toString("utf8"),
  ) as { type: string; origin: string };
  expect(clientData).toMatchObject({ type: "webauthn.create", origin: local.origin });
  expect(Buffer.from(credential.response.attestationObject, "base64url").length).toBeGreaterThan(37);

  await page.getByTestId("passkey").getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Remove the passkey" }).click();
  await expect(page.getByText("No passkey yet.")).toBeVisible();
  expect(await writes(page, /^\/me\/passkeys\/pk-1$/)).toHaveLength(1);
});
