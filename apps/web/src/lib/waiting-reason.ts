// SPDX-License-Identifier: Apache-2.0
/**
 * What a waiting request says, in words a person reads (S63-91). A workflow's human step carries one line,
 * `what` (`GET /me/pending`); when a stage stopped on a failure that line is the machine's own reason, such as
 * `the gateway refused the run's key: {'code': -32603, ...}`. The Ask screens never show that raw: a known
 * reason becomes a sentence of the catalogue, any other line that reads like a machine's becomes "a step
 * stopped on a technical error", and the original stays behind a "Details" disclosure (`detail`), with anything
 * shaped like a key cut out. A line written for a person (a question) is shown as it is.
 */
import type { MessageKey } from "@/lib/i18n";

export type WaitingReasonKey = Extract<MessageKey, `ask.waiting.${string}`>;

export interface PlainWaiting {
  /** The sentence to show instead of the line; null when the line is already for a person. */
  key: WaitingReasonKey | null;
  /** The original line, for the "Details" disclosure; null when there is nothing more to show. */
  detail: string | null;
}

/**
 * The reasons the platform words itself (`tranibor_core.exit_codes`, the gateway's budget refusal), matched on
 * their own phrases so that a person's question that merely mentions a budget is not taken for one.
 */
const KNOWN: ReadonlyArray<readonly [RegExp, WaitingReasonKey]> = [
  [/gateway refused the run's key|budget has been exceeded|budget is spent|is over its budget/i, "ask.waiting.budget"],
  [/agent backend unreachable/i, "ask.waiting.unreachable"],
  [/could not clone the repository/i, "ask.waiting.cloneFailed"],
  [/invalid result after repair attempts/i, "ask.waiting.invalidResult"],
];

/** What only a machine writes: a dict or JSON body, an RPC error code, a traceback, an exception's name. */
const TECHNICAL = /\{\s*['"]\w+['"]\s*:|-32\d{3}\b|Traceback \(most recent call last\)|\b[A-Z]\w*(Error|Exception)\b|\bHTTP\/\d|\bstatus[_ ]code\b/;

/** Anything shaped like a credential (`sk-…`, a bearer token) is cut from the detail shown. */
const SECRET = /\b(sk|rk|pk)-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._~+/-]{8,}=*/g;

export function redacted(text: string): string {
  return text.replace(SECRET, (match) => (match.startsWith("Bearer") ? "Bearer …" : `${match.slice(0, 3)}…`));
}

export function plainWaiting(what: string): PlainWaiting {
  for (const [pattern, key] of KNOWN) if (pattern.test(what)) return { key, detail: redacted(what) };
  if (TECHNICAL.test(what)) return { key: "ask.waiting.technical", detail: redacted(what) };
  return { key: null, detail: null };
}
