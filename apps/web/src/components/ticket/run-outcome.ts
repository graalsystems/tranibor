// SPDX-License-Identifier: Apache-2.0
/**
 * Why a run ended, in words (S59-07). The cost table showed only the first characters of the summary, so
 * four triage runs read as four identical lines and the growing cost had no explanation.
 */
import { translate, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { runStatusWord } from "@/lib/statuses";

const english: Translate = (key, values) => translate("en", key, values);

const REASONS: Record<string, MessageKey> = {
  max_turns: "workflow.runOutcome.maxTurns",
  max_minutes: "workflow.runOutcome.maxMinutes",
  limit: "workflow.runOutcome.limit",
  budget: "workflow.runOutcome.budget",
  tests: "workflow.runOutcome.tests",
  lint: "workflow.runOutcome.lint",
  typecheck: "workflow.runOutcome.typecheck",
  ci: "workflow.runOutcome.ci",
  scope: "workflow.runOutcome.scope",
  invalid_result: "workflow.runOutcome.invalidResult",
  agent_error: "workflow.runOutcome.agentError",
  question: "workflow.runOutcome.question",
  configuration: "workflow.runOutcome.configuration",
};

export type RunLike = {
  status?: string | null;
  result?: { status?: string | null; reason?: string | null } | null;
};

/** `done`, `failed` or the run's status, with the cause in words when it did not succeed. */
export function runOutcome(
  run: RunLike,
  t: Translate = english,
): { tone: "ok" | "bad" | "neutral"; label: string } {
  const status = run.result?.status ?? run.status ?? "";
  if (status === "done" || status === "succeeded")
    return { tone: "ok", label: t("workflow.runOutcome.done") };
  const reason = run.result?.reason ?? null;
  if (status === "failed" || reason) {
    const known = reason ? REASONS[reason] : undefined;
    return {
      tone: "bad",
      label: known
        ? t(known)
        : reason
          ? reason.replace(/_/g, " ")
          : t("workflow.runOutcome.failed"),
    };
  }
  return {
    tone: "neutral",
    label: status ? runStatusWord(status, t) : t("workflow.runOutcome.running"),
  };
}
