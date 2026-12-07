import { expect, type CDPSession, type Locator, type Page, type Response } from "@playwright/test";

/** What both relay specs share: a 390x844 touch phone, its authenticator, and what a phone's page must fit. */
export const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } as const;

export function need(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set: this spec is run by tests/relay/test_scenario_one.py`);
  return value;
}

/** Chromium's virtual authenticator, answering as a phone's screen lock would (user verified). */
export async function virtualAuthenticator(page: Page): Promise<{ client: CDPSession; id: string }> {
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
  return { client, id: authenticatorId };
}

/** Passkey signatures the authenticator made: the sum of its credentials' counters. */
export async function signatures(authenticator: { client: CDPSession; id: string }): Promise<number> {
  const { credentials } = await authenticator.client.send("WebAuthn.getCredentials", {
    authenticatorId: authenticator.id,
  });
  return credentials.reduce((total, credential) => total + credential.signCount, 0);
}

/**
 * The certificate the page was served over: issued by the test CA. Its name is the Python side's to check (the
 * certificate carries the host in its subject alternative name only, which Playwright does not expose); the
 * browser reached `host` over it, since the page loaded at all.
 */
export async function servedOver(response: Response | null, issuerPart: string, host: string): Promise<void> {
  expect(response?.url() ?? "", "the page is not on the relay's name").toContain(`https://${host}/`);
  const details = await response?.securityDetails();
  expect(details, "the page was not served over TLS").toBeTruthy();
  expect(details?.issuer ?? "", "the certificate is not the test CA's").toContain(issuerPart);
  expect(details?.validTo ?? 0, "the certificate is expired").toBeGreaterThan(Date.now() / 1000);
}

/** The page does not scroll sideways, and none of `targets` is a target under 44 px. */
export async function fitsAPhone(page: Page, where: string, ...targets: Locator[]): Promise<void> {
  await page.waitForLoadState("networkidle");
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width, `${where} scrolls sideways`).toBeLessThanOrEqual(390);
  for (const target of targets) {
    await expect(target, `${where}: a target is missing`).toBeVisible();
    const box = await target.boundingBox();
    expect(box?.height ?? 0, `${where}: a target is under 44 px high`).toBeGreaterThanOrEqual(44);
    expect(box?.width ?? 0, `${where}: a target is under 44 px wide`).toBeGreaterThanOrEqual(44);
  }
}
