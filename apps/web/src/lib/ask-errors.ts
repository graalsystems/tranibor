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
  "model_error",
  "max_turns",
  "tool_calls_exceeded",
  "cancelled",
  "no_assistant_available",
  "assistant_unavailable",
  "turn_limit_reached",
  "turn_running",
  "turn_on_another_replica",
  "runner_turn_not_served",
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
  // Only this client can tell these two:
  "network_lost",
  "tool_failed",
] as const;

export type AskErrorCode = (typeof ASK_ERROR_CODES)[number];

const KNOWN = new Set<string>(ASK_ERROR_CODES);

/** The catalogue key of the message for `code`; the generic one when the code is missing or unknown. */
export function askErrorKey(code: string | null | undefined): MessageKey {
  return (code && KNOWN.has(code) ? `ask.error.${code}` : "ask.error.unknown") as MessageKey;
}

/** The code behind whatever a turn threw: a refusal's code, `network_lost` for a fetch that never answered. */
export function askErrorCodeOf(cause: unknown): string | undefined {
  if (cause instanceof ApiError) return cause.problem.code;
  if (cause instanceof TypeError) return "network_lost"; // fetch rejects with a TypeError when the network fails
  return undefined;
}
