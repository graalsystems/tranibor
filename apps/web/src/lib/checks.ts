// SPDX-License-Identifier: Apache-2.0
/**
 * What a step checked (ADR 0316): `evidence.checks`, written by the agent or the job for what it
 * verified (a scan, a data-quality rule, a document's conformity) and by the runner for the repository's
 * commands. The console shows them under the step on the journey map and in its panel, whatever the
 * trade: no check name is special, except the three the runner writes, whose label it translates.
 */
import type { StageResult } from "@tranibor/contracts/api";

import type { MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";

export type Check = NonNullable<
  NonNullable<StageResult["evidence"]>["checks"]
>[number];

const ICON: Record<Check["outcome"], string> = {
  passed: "✓",
  failed: "✗",
  warning: "⚠",
  info: "·",
};

/** The order a box shows them in: what went wrong first, so it is the line a person sees. */
const RANK: Record<Check["outcome"], number> = {
  failed: 0,
  warning: 1,
  passed: 2,
  info: 3,
};

/** The runner's own checks (ADR 0316 §2), named the same in every project: their label is translated. */
const RUNNER_LABELS: Record<string, MessageKey> = {
  tests: "workflow.checks.tests",
  lint: "workflow.checks.lint",
  typecheck: "workflow.checks.typecheck",
};

/** The checks an evidence holds, in the order it gives them; `[]` when it has none or is malformed. */
export function checksOf(evidence: Record<string, unknown> | null | undefined): Check[] {
  const raw = evidence?.checks;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (check): check is Check =>
      typeof check === "object" &&
      check !== null &&
      typeof (check as Check).name === "string" &&
      typeof (check as Check).label === "string" &&
      (check as Check).outcome in ICON,
  );
}

function measured(evidence: Record<string, unknown> | null | undefined, name: string): boolean {
  const list = evidence?.measured;
  return Array.isArray(list) && list.includes(`checks.${name}`);
}

/** A check's label: the runner's three in the reader's language, every other as its author wrote it. */
export function checkLabel(
  check: Check,
  evidence: Record<string, unknown> | null | undefined,
  t: Translate,
): string {
  const key = RUNNER_LABELS[check.name];
  return key && measured(evidence, check.name) ? t(key) : check.label;
}

/** "37/37", "12", or nothing: what was counted. */
export function checkCount(check: Check): string {
  if (check.total == null) return check.passed == null ? "" : String(check.passed);
  return check.passed == null ? String(check.total) : `${check.passed}/${check.total}`;
}

/** One check in a few words: "✓ Tests 37/37". */
export function checkLine(
  check: Check,
  evidence: Record<string, unknown> | null | undefined,
  t: Translate,
): string {
  return [ICON[check.outcome], checkLabel(check, evidence, t), checkCount(check)]
    .filter(Boolean)
    .join(" ");
}

/** How many a box shows before it says "+n". */
export const CHECKS_ON_A_BOX = 2;

/** What a box on the journey map says of a step's checks: the worst first, two at most, then "+n"; `null`
 * when the step lists none (the map then falls back on its test count, #3242). */
export function checksDetail(
  evidence: Record<string, unknown> | null | undefined,
  t: Translate,
): string | null {
  const checks = checksOf(evidence);
  if (!checks.length) return null;
  const shown = [...checks]
    .sort((a, b) => RANK[a.outcome] - RANK[b.outcome])
    .slice(0, CHECKS_ON_A_BOX)
    .map((check) => checkLine(check, evidence, t));
  const more = checks.length - CHECKS_ON_A_BOX;
  return more > 0 ? `${shown.join("  ")}  +${more}` : shown.join("  ");
}

/** A check's value in a list beside its label: "✓ 37/37 — 0 critical". */
export function checkValue(check: Check): string {
  const head = [ICON[check.outcome], checkCount(check)].filter(Boolean).join(" ");
  return check.detail ? `${head} — ${check.detail}` : head;
}

/**
 * A panel's rows for the checks, as [label, value, contract field], and the names of the runner's
 * checks they show, whose former fact rows (`tests_run`, `lint`, `typecheck`) a panel then leaves out.
 */
export function checkRows(
  evidence: Record<string, unknown> | null | undefined,
  t: Translate,
): { rows: [string, string, string][]; shown: Set<string> } {
  const checks = checksOf(evidence);
  return {
    rows: checks.map((check) => [
      checkLabel(check, evidence, t),
      checkValue(check),
      `checks.${check.name}`,
    ]),
    shown: new Set(checks.map((check) => check.name)),
  };
}
