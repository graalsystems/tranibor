// SPDX-License-Identifier: Apache-2.0
import type {
  LentSubscriptionChoice,
  LentSubscriptionValue,
  MyLentSubscription,
  MyLentSubscriptionList,
} from "@/lib/types";

/**
 * The demo's AI accounts of the signed-in person (ADR 0303): a Claude subscription, not connected at first, in an
 * organisation that lets it serve the projects that do not mask secrets. What is pasted is not kept.
 */
const FIRST: LentSubscriptionChoice = { serves: "personal", projects: [], on_stop: "ask" };
let account: MyLentSubscription = {
  provider: "anthropic",
  lent: false,
  updated_at: null,
  choice: null,
  stopped: null,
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
    return structuredClone(list);
  }
  if (bare !== "/me/lent-subscriptions/anthropic") return undefined;
  if (method === "PUT") {
    const choice = (body as LentSubscriptionValue).choice ?? account.choice ?? FIRST;
    account = { ...account, lent: true, updated_at: new Date().toISOString(), choice, stopped: null };
  } else if (method === "PATCH") {
    account = { ...account, choice: body as LentSubscriptionChoice };
  } else if (method === "DELETE") {
    account = { ...account, lent: false, updated_at: null, choice: null, stopped: null };
    return null;
  }
  return structuredClone(account);
}
