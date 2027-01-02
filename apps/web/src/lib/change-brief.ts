// SPDX-License-Identifier: Apache-2.0
/**
 * What a pull request approval carries (S101-06, ADR 0331 §5): the platform reads, when it asks a maintainer
 * to approve, what the work item's steps already answered — risk, size, each step's verdict and each review's
 * `## Suggestions` — and keeps it in the request's payload under `change_brief`. A payload is free-form: this
 * reads it defensively, and an entry that is not what it should be is left out, never shown half.
 */

export interface BriefVerdict {
  /** The step that gave it (`t-review`), and who: the agent, else the step's actor. */
  step: string | null;
  by: string | null;
  output: string;
  value: string;
}

export interface BriefSuggestions {
  step: string | null;
  by: string | null;
  /** The review it comes from (`review_markdown`, `security_review_markdown`). */
  output: string;
  /** Markdown: the review's `Suggestions` section. */
  text: string;
}

/** What the judging steps recommend, never without the reason of the one that decides. */
export interface BriefRecommendation {
  decision: "approve" | "send_back";
  step: string | null;
  by: string | null;
  reason: string;
}

export interface ChangeBrief {
  recommendation: BriefRecommendation | null;
  risk: string | null;
  size: string | null;
  verdicts: BriefVerdict[];
  suggestions: BriefSuggestions[];
}

/** The verdicts that let a change through; any other is a step that held it back. */
const PASSING = new Set(["approve", "approved", "pass", "passed", "ok", "lgtm"]);

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function entries(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter(
        (entry): entry is Record<string, unknown> =>
          typeof entry === "object" && entry !== null && !Array.isArray(entry),
      )
    : [];
}

function recommendationOf(value: unknown): BriefRecommendation | null {
  const [entry] = entries([value]);
  if (!entry) return null;
  const reason = text(entry.reason);
  const decision = entry.decision;
  return reason && (decision === "approve" || decision === "send_back")
    ? { decision, step: text(entry.step), by: text(entry.by), reason }
    : null;
}

/** The brief of a request's payload, or `null` when it carries none. */
export function changeBriefOf(
  payload: Record<string, unknown> | null | undefined,
): ChangeBrief | null {
  const raw = payload?.change_brief;
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  const brief = raw as Record<string, unknown>;
  const verdicts = entries(brief.verdicts).flatMap((entry) => {
    const value = text(entry.value);
    const output = text(entry.output) ?? "verdict";
    return value
      ? [{ step: text(entry.step), by: text(entry.by), output, value }]
      : [];
  });
  const suggestions = entries(brief.suggestions).flatMap((entry) => {
    const body = text(entry.text);
    const output = text(entry.output);
    return body && output
      ? [{ step: text(entry.step), by: text(entry.by), output, text: body }]
      : [];
  });
  const found: ChangeBrief = {
    recommendation: recommendationOf(brief.recommendation),
    risk: text(brief.risk),
    size: text(brief.size),
    verdicts,
    suggestions,
  };
  const empty =
    !found.recommendation &&
    !found.risk && !found.size && !verdicts.length && !suggestions.length;
  return empty ? null : found;
}

/**
 * The requests a person decides a step by — an approval, or a task (a human step with a form): both may
 * approve a pull request and carry its brief. LEARNING-187's `t-approve-pr`, a task with a form and an
 * attestation, carried none while only an approval's was read.
 */
const JUDGING_KINDS = new Set(["approval", "task"]);

/** The brief of a pending request, or `null` when its kind never carries one (a question, a scope change). */
export function requestBriefOf(
  request:
    | { kind: string; payload?: Record<string, unknown> | null }
    | null
    | undefined,
): ChangeBrief | null {
  return request && JUDGING_KINDS.has(request.kind)
    ? changeBriefOf(request.payload)
    : null;
}

/** Whether a verdict lets the change through (`approve`), case and spaces aside. */
export function verdictPasses(value: string): boolean {
  return PASSING.has(value.trim().toLowerCase());
}

/** Who gave a verdict or a suggestion, as a reader says it: `security-reviewer` → "Security reviewer". */
export function whoSaid(entry: { by: string | null; step: string | null }): string {
  const name = entry.by ?? entry.step ?? "";
  const words = name.replace(/^t-/, "").replace(/[-_]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "";
}
