// SPDX-License-Identifier: Apache-2.0
/**
 * What a waiting request says, in words a person reads (S63-91). A workflow's human step carries one line,
 * `what` (`GET /me/pending`); when a stage stopped on a failure that line is the machine's own reason, such as
 * `the gateway refused the run's key: {'code': -32603, ...}`, and it opens with the machine's own words. The Ask
 * screens never show that raw: a known reason becomes a sentence of the catalogue, any other line that reads like
 * a machine's becomes "a step stopped on a technical error", and the original stays behind a "Details" disclosure
 * (`detail`), with anything shaped like a key cut out. A line written for a person (a question) is shown as it is.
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
 * The line of an exit the executor reports: `runner exited with 30 (Error: agent backend unreachable)`
 * (`tranibor_adapters.executor`), or the runner's sentence alone. `sentence` is the runner's own, from
 * `tranibor_core.exit_codes`, as a pattern source.
 */
function exit(sentence: string): RegExp {
  return new RegExp(`^(?:runner exited with -?\\d+ \\(\\w+: )?${sentence}(?:$|[):])`);
}

/**
 * The reasons the platform words itself, matched on the machine's own shape only: the exact sentence the runner
 * writes (`tranibor_core.exit_codes`, `the gateway refused the run's key: …` of `tranibor_runner.runner`), the
 * gateway's own refusal (LiteLLM's `Budget has been exceeded! Current cost: …`) or the orchestrator's own refusal of
 * a stage, at the very start of the line (the budget suffix of a stage's summary at its very end). A
 * person's question that merely names a budget, an exception or a status code is never taken for one: the
 * question is what waits for them, and it is shown as it is.
 */
const KNOWN: ReadonlyArray<readonly [RegExp, WaitingReasonKey]> = [
  [exit("the gateway refused the run's key"), "ask.waiting.budget"],
  [/^Budget has been exceeded! Current cost:/, "ask.waiting.budget"],
  // The orchestrator's own refusals before a stage starts (`activities/stage_refusals.py`): too little left under a
  // cap (`Reservation.describe()`: `0.02 $ left (bound by ticket; …)`), or every stage the policy allows already ran.
  [/^the stage `[^`]+` did not start: -?[\d.]+ \$ left \(bound by /, "ask.waiting.budget"],
  [/^the stage `[^`]+` did not start: the work item already ran \d+ agent stages\b/, "ask.waiting.stageCap"],
  // A stage that spent past the ticket's budget: its summary with the interpreter's suffix (`interpreter_parts/stages.py`).
  [/(?:^|\s)\(work item budget exceeded\)$/, "ask.waiting.budget"],
  [exit("agent backend unreachable"), "ask.waiting.unreachable"],
  [exit("could not clone the repository"), "ask.waiting.cloneFailed"],
  [exit("invalid result after repair attempts"), "ask.waiting.invalidResult"],
];

/**
 * What only a machine writes: a dict or JSON body, a JSON-RPC error code, a traceback, a line that opens on an
 * exception's name and a colon (`RuntimeError: boom`, the last line of a traceback), or one of the executor's and
 * runner's own openings (`runner exited with 137 (OOMKilled)`, `runner never started: …`, `stopped by the runner:
 * …`). An exception's name, `HTTP/1.1` or "status code" inside a sentence is a person's words, not a machine's.
 */
const TECHNICAL = new RegExp(
  [
    /\{\s*['"]\w+['"]\s*:/.source,
    /-32\d{3}\b/.source,
    /Traceback \(most recent call last\)/.source,
    /^(?:[\w.]+\.)?[A-Z]\w*(?:Error|Exception): /.source,
    /^(?:runner|egress gate) exited with -?\d+\b/.source,
    /^runner never started: /.source,
    /^the agent did not start \(/.source,
    /^stopped by the runner: /.source,
  ].join("|"),
);

/** Anything shaped like a credential (`sk-…`, a bearer token) is cut from the detail shown. */
const SECRET = /\b(sk|rk|pk)-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._~+/-]{8,}=*/g;

export function redacted(text: string): string {
  return text.replace(SECRET, (match) => (match.startsWith("Bearer") ? "Bearer …" : `${match.slice(0, 3)}…`));
}

export function plainWaiting(what: string): PlainWaiting {
  const line = what.trim();
  for (const [pattern, key] of KNOWN) if (pattern.test(line)) return { key, detail: redacted(what) };
  if (TECHNICAL.test(line)) return { key: "ask.waiting.technical", detail: redacted(what) };
  return { key: null, detail: null };
}
