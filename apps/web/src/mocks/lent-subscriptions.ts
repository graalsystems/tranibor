// SPDX-License-Identifier: Apache-2.0
import type {
  LentSubscriptionChoice,
  LentSubscriptionUsage,
  LentSubscriptionValue,
  MyLentSubscription,
  MyLentSubscriptionList,
} from "@/lib/types";

/**
 * The demo's AI accounts of the signed-in person (ADR 0303): a Claude subscription, not connected at first, in an
 * organisation that lets it serve the projects that do not mask secrets. What is pasted is not kept.
 */
const FIRST: LentSubscriptionChoice = { serves: "personal", projects: [], on_stop: "ask", reserve_percent: 0, ask: false };

/** The demo's account has served a few runs: a week more than half used, whatever its person keeps. */
function usage(reserve: number): LentSubscriptionUsage {
  const within = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();
  const week = { window: "seven_day" as const, used_percent: 62, resets_at: within(61) };
  return {
    measured_at: within(-1),
    windows: [{ window: "five_hour", used_percent: 18, resets_at: within(3) }, week],
    reserved_until: reserve > 0 && week.used_percent >= 100 - reserve ? week.resets_at : null,
    days: 7,
    runs: 9,
    answers: 24,
    tokens_in: 4_180_000,
    tokens_out: 96_000,
    tokens_cached: 3_720_000,
  };
}

let account: MyLentSubscription = {
  provider: "anthropic",
  lent: false,
  updated_at: null,
  choice: null,
  stopped: null,
  usage: null,
  check: null,
};

export function lentSubscriptionsApi(method: string, bare: string, body: unknown): unknown {
  if (method === "GET" && bare === "/me/lent-subscriptions") {
    const list: MyLentSubscriptionList = {
      open: true,
      items: [account],
      in_projects: "unmasked_projects",
      projects: [
        { slug: "checkout-web", name: "Checkout web", refused: "masked" },
        { slug: "billing-api", name: "Billing API", refused: null },
      ],
    };
    const answer = structuredClone(list);
    // The demo's check ends between two reads, as the platform's does while the card waits.
    if (account.check?.state === "running") {
      account = { ...account, check: { state: "ok", at: new Date().toISOString() } };
    }
    return answer;
  }
  if (method === "POST" && bare === "/me/lent-subscriptions/anthropic/check") {
    account = { ...account, check: { state: "running", at: new Date().toISOString() } };
    return structuredClone(account);
  }
  if (bare !== "/me/lent-subscriptions/anthropic") return undefined;
  if (method === "PUT") {
    const choice = (body as LentSubscriptionValue).choice ?? account.choice ?? FIRST;
    const at = new Date().toISOString();
    account = { ...account, lent: true, updated_at: at, choice, stopped: null, check: null, usage: usage(choice.reserve_percent ?? 0) };
  } else if (method === "PATCH") {
    const choice = body as LentSubscriptionChoice;
    account = { ...account, choice, usage: usage(choice.reserve_percent ?? 0) };
  } else if (method === "DELETE") {
    account = { ...account, lent: false, updated_at: null, choice: null, stopped: null, usage: null, check: null };
    return null;
  }
  return structuredClone(account);
}
