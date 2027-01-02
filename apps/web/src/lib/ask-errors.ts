// SPDX-License-Identifier: Apache-2.0
/**
 * Why a turn of a discussion did not go through, in words a person can act on (S63-47, ADR 0236). The API
 * names the reason with a stable code (the `code` of a problem, of the stream's `error` event, or the `error`
 * of a failed answer); each code has an `ask.error.<code>` message in the English and French catalogues, and
 * `tests/web/test_ask_error_messages.py` fails when the API names a code that has none. A reason this table
 * does not know shows the generic message, never the server's wording (it is English and meant for logs).
 */
import { ApiError } from "./api";
import type { MessageKey } from "./i18n/en";

/** The codes the conversation API can answer with, and the ones only this client can tell. */
export const ASK_ERROR_CODES = [
  "budget_exceeded",
  "budget_exhausted",
  // A member's space (ADR 0348 §6): outside the space policy's audience, or past the monthly cap per person.
  "space_spend_refused",
  "model_error",
  "max_turns",
  "output_cut",
  "tool_calls_exceeded",
  "cancelled",
  "no_assistant_available",
  "assistant_unavailable",
  "turn_limit_reached",
  "turn_running",
  "turn_on_another_replica",
  "model_not_choosable",
  // A turn placed on the person's own runner (S89-41, ADR 0262 §11, ADR 0264 §8):
  "runner_offline",
  "runner_lost",
  "runner_exited",
  "runner_not_offered",
  "runner_unsupported",
  "subscription_limited",
  "subscription_unauthorized",
  "timeout",
  "not_ready",
  "agent_error",
  "lease_lost",
  // A turn on the AI account its person lent, in a runner of the platform (ADR 0307):
  "lent_account_limited",
  "lent_account_signed_out",
  "lent_account_failed",
  "conversation_closed",
  "nothing_to_replace",
  "model_without_vision",
  "mention_unreadable",
  // A usage rule of the organisation (ADR 0406):
  "usage_confirm",
  "usage_stopped",
  // Only this client can tell these (the last two from the HTTP status, the others from what it saw):
  "network_lost",
  "tool_failed",
  "no_access",
  "not_found",
] as const;

export type AskErrorCode = (typeof ASK_ERROR_CODES)[number];

const KNOWN = new Set<string>(ASK_ERROR_CODES);

/** The catalogue key of the message for `code`; the generic one when the code is missing or unknown. */
export function askErrorKey(code: string | null | undefined): MessageKey {
  return (code && KNOWN.has(code) ? `ask.error.${code}` : "ask.error.unknown") as MessageKey;
}

/** What each browser's `fetch` says when the network failed (Chrome, Firefox, Safari): other TypeErrors are bugs. */
const NETWORK_FAILURE = /failed to fetch|network ?error|load failed|network request failed/i;

/**
 * The code behind whatever a turn threw: a refusal's own code when this table knows it, else one drawn from its
 * status (401 and 403 are `no_access`, 404 is `not_found`), else the code as sent; `network_lost` for a fetch
 * that never answered. Any other error has no code: it shows the generic message.
 */
export function askErrorCodeOf(cause: unknown): string | undefined {
  if (cause instanceof ApiError) {
    const code = cause.problem.code;
    if (code && KNOWN.has(code)) return code;
    if (cause.status === 401 || cause.status === 403) return "no_access";
    if (cause.status === 404) return "not_found";
    return code;
  }
  if (cause instanceof TypeError && NETWORK_FAILURE.test(cause.message)) return "network_lost";
  return undefined;
}

/** S102-28: the codes of a turn its budget stopped, refused before it started or cut on its way. */
export function isBudgetRefusal(code: string | null | undefined): boolean {
  return code === "budget_exhausted" || code === "budget_exceeded";
}

/** The cap a refusal names (`cap` of the problem), when it names one. */
export function refusedCapOf(cause: unknown): string | undefined {
  if (!(cause instanceof ApiError)) return undefined;
  const cap = (cause.problem as { cap?: unknown }).cap;
  return typeof cap === "string" ? cap : undefined;
}
