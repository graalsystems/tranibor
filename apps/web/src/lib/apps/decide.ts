// SPDX-License-Identifier: Apache-2.0
/**
 * One press of a person, sent once (S112-31). A press has one `Idempotency-Key`, kept while the same
 * decision is tried again: after no answer or a 5xx, and after "Not sent. Try again". Nothing here sends a
 * decision the person did not press: a card that changed is handed back, never decided again.
 */
import type { AppCard, AppDecision } from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";

export type Refusal = "phoneNeeded" | "suspended" | "signedOut" | "invalid" | "gone";

export type DecisionOutcome =
  /** The API answered 202: the card as it now is. */
  | { kind: "sent"; card: AppCard }
  | { kind: "changed"; card?: AppCard }
  | { kind: "already" }
  /** Nobody knows, or not now: pressing again sends the same key. */
  | { kind: "unsent" }
  | { kind: "refused"; why: Refusal }
  /** Another decision on this card is on its way. */
  | { kind: "busy" };

const RETRY_AFTER_MS = [500, 1500];
/** A phone that lost the network can wait for ever; past this, it is no answer. */
export const ANSWER_WITHIN_MS = 20_000;

const keys = new Map<string, string>();
const flying = new Map<string, { print: string; outcome: Promise<DecisionOutcome> }>();

/** The same words for the same decision, whatever order its values were typed in. */
const stable = (value: unknown): string =>
  JSON.stringify(value, (_, v: unknown) =>
    typeof v === "object" && v !== null && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1)))
      : v,
  );

function answered<T>(promise: Promise<T>): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("no answer")), ANSWER_WITHIN_MS);
  });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

function refusal(error: ApiError): DecisionOutcome {
  const { code, card } = error.problem as { code?: string; card?: AppCard };
  if (error.status === 409) {
    if (code === "changed_since") return { kind: "changed", card };
    if (code === "already_decided") return { kind: "already" };
    if (code === "phone_needed") return { kind: "refused", why: "phoneNeeded" };
    if (code === "app_suspended") return { kind: "refused", why: "suspended" };
    return { kind: "unsent" };
  }
  if (error.status === 401) return { kind: "refused", why: "signedOut" };
  if (error.status === 404) return { kind: "refused", why: "gone" };
  if (error.status === 408 || error.status === 429) return { kind: "unsent" };
  return { kind: "refused", why: "invalid" };
}

async function send(
  org: string,
  app: string,
  item: string,
  body: AppDecision,
  print: string,
): Promise<DecisionOutcome> {
  const key = keys.get(print) ?? crypto.randomUUID();
  keys.set(print, key);
  for (let attempt = 0; ; attempt += 1) {
    try {
      const receipt = await answered(appApi.decide(org, app, item, body, key));
      keys.delete(print);
      return { kind: "sent", card: receipt.card };
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) {
        const outcome = refusal(error);
        // A key the server saw with other words is burnt; an unsent press keeps its own.
        if (outcome.kind !== "unsent" || (error.problem as { code?: string }).code === "key_reused")
          keys.delete(print);
        return outcome;
      }
      const wait = RETRY_AFTER_MS[attempt];
      if (wait === undefined) return { kind: "unsent" };
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
}

export function decide(
  org: string,
  app: string,
  item: string,
  body: AppDecision,
): Promise<DecisionOutcome> {
  const card = `${org}/${app}/${item}`;
  const print = `${card}\n${stable(body)}`;
  const already = flying.get(card);
  if (already) {
    return already.print === print ? already.outcome : Promise.resolve({ kind: "busy" });
  }
  const outcome = send(org, app, item, body, print).finally(() => flying.delete(card));
  flying.set(card, { print, outcome });
  return outcome;
}
