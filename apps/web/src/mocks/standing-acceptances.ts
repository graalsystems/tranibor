// SPDX-License-Identifier: Apache-2.0
import type { StandingAcceptance, StandingAcceptanceList, StandingAcceptanceRequest } from "@/lib/types";

/**
 * The demo's agreements to accept work items in advance (ADR 0404): none at first, for a person who maintains two
 * projects, one of which admits only what they opened themselves.
 */
const PROJECTS: StandingAcceptanceList["projects"] = [
  { slug: "billing-api", name: "Billing API", admits: "maintainers" },
  { slug: "checkout-web", name: "Checkout web", admits: "mine" },
];
const DAY = 24 * 3_600_000;

let given: StandingAcceptance[] = [];

export function standingAcceptancesApi(method: string, bare: string, body: unknown): unknown {
  if (bare === "/me/standing-acceptances") {
    if (method === "GET") {
      const list: StandingAcceptanceList = { items: given, projects: PROJECTS, open_items: 0 };
      return structuredClone(list);
    }
    if (method === "POST") {
      const asked = body as StandingAcceptanceRequest;
      const now = Date.now();
      const agreement: StandingAcceptance = {
        id: `standing-${now}`,
        project: asked.project ?? null,
        openers: asked.openers ?? "maintainers",
        max_open: asked.max_open ?? 10,
        given_at: new Date(now).toISOString(),
        expires_at: new Date(now + (asked.days ?? 90) * DAY).toISOString(),
        ended: null,
      };
      // One agreement by place, as the platform keeps it: a new one replaces the one before.
      given = [...given.filter((each) => each.project !== agreement.project), agreement];
      return structuredClone(agreement);
    }
  }
  const one = /^\/me\/standing-acceptances\/([^/]+)$/.exec(bare);
  if (method === "DELETE" && one) {
    given = given.filter((each) => each.id !== decodeURIComponent(one[1]!));
    return null;
  }
  return undefined;
}
