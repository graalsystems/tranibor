// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { Fragment, type ReactNode } from "react";
import { ReadState } from "@/components/ui";
import { DECISION_HUE } from "@/components/workflows/map/layout";
import {
  CONFIDENCE_SUFFIX,
  transitions,
  type WorkflowDocument,
} from "@/components/workflows/document";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { percent } from "@/lib/format";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { QuestionCalibration, StepCalibration } from "@/lib/types";
import { HUE_CLASSES } from "@/lib/workflow-hue";

/** The accuracy a suggested threshold must reach, as the API defaults it (ADR 0121 §7). */
export const DEFAULT_TARGET_ACCURACY = 0.9;

/** Where a decision step's calibration is read: its project, its workflow and the thresholds its `when` sets. */
export type CalibrationSource = {
  project: string;
  workflow: string;
  /** The threshold the workflow's `when` sets on each question's probability, by question. */
  thresholds?: Record<string, number>;
};

const english: Translate = (key, values) => translate("en", key, values);

/** A translated sentence with nodes in the place of its `{name}` placeholders (ADR 0241). */
export function withNodes(
  text: string,
  nodes: Record<string, ReactNode>,
): ReactNode {
  const parts = text.split(/\{(\w+)\}/);
  return (
    <>
      {parts.map((part, index) =>
        index % 2 === 0 ? (
          part
        ) : (
          <Fragment key={index}>
            {part in nodes ? nodes[part] : `{${part}}`}
          </Fragment>
        ),
      )}
    </>
  );
}

/** A translated sentence with `node` in the place of its `{name}` placeholder (ADR 0241). */
export function withNode(
  text: string,
  name: string,
  node: ReactNode,
): ReactNode {
  return withNodes(text, { [name]: node });
}

/** A threshold, as the workflow writes it. */
const threshold = (value: number) => value.toFixed(2);

/** The lowest probability a condition lets through: its `gte` or `gt`; nothing for an equality or an upper bound. */
function lowerBound(condition: unknown): number | null {
  if (!condition || typeof condition !== "object" || Array.isArray(condition))
    return null;
  const { gte, gt } = condition as { gte?: unknown; gt?: unknown };
  const bound =
    typeof gte === "number" ? gte : typeof gt === "number" ? gt : null;
  return bound !== null && Number.isFinite(bound) ? bound : null;
}

/**
 * The threshold a workflow sets on each question's probability: the `when` of the exits of the state a
 * decision leads to compares `<question>_confidence` with `gte` (or `gt`). Two exits with two
 * thresholds: the lowest, the one that lets the most answers through.
 */
export function workflowThresholds(
  document: WorkflowDocument | undefined,
  state: string,
): Record<string, number> {
  const found: Record<string, number> = {};
  for (const exit of transitions(document)) {
    if (exit.from !== state) continue;
    for (const [output, condition] of Object.entries(exit.when ?? {})) {
      if (!output.endsWith(CONFIDENCE_SUFFIX)) continue;
      const bound = lowerBound(condition);
      if (bound === null) continue;
      const question = output.slice(0, -CONFIDENCE_SUFFIX.length);
      const known = found[question];
      found[question] = known === undefined ? bound : Math.min(known, bound);
    }
  }
  return found;
}

/** A step's calibration from the ledger (S52-05): absent while it loads, its error when the API refuses. */
export function useStepCalibration(
  project: string,
  workflow: string,
  step: string,
) {
  return useQuery({
    queryKey: ["step-calibration", project, workflow, step],
    queryFn: () =>
      api.stepCalibration(project, workflow, step, DEFAULT_TARGET_ACCURACY),
    retry: false,
    staleTime: 60_000,
  });
}

/** What the ledger measures, a step's or the routing's (ADR 0123 §4): the questions, the target, the floor. */
export type MeasuredDecisions = Pick<
  StepCalibration,
  "target_accuracy" | "min_observed" | "questions"
>;

/** The read of a calibration, as `useStepCalibration` (or the routing's) returns it. */
export type CalibrationRead = UseQueryResult<MeasuredDecisions>;

/**
 * What the card says about the threshold a decision is held to, and when nothing is recorded: a
 * step's is the `when` of its workflow, the routing's the project's minimum confidence.
 */
export type ThresholdWording = {
  /** The start of the sentence that says where the threshold lets an answer through. */
  lets: (output: ReactNode, value: string, t: Translate) => ReactNode;
  /** No threshold is set. */
  none: (output: ReactNode, t: Translate) => ReactNode;
  /** The threshold, named at the start of a sentence: "The workflow's threshold" (a message key). */
  named: MessageKey;
  /** Nothing recorded yet (a message key). */
  empty: MessageKey;
};

/** A decision step's wording: its threshold is the workflow's `when`. */
export const STEP_WORDING: ThresholdWording = {
  lets: (output, value, t) =>
    withNode(t("workflow.calibration.stepLets", { value }), "output", output),
  none: (output, t) => (
    <>
      {t("workflow.calibration.stepNoneBefore")}
      <code>when</code>
      {withNode(t("workflow.calibration.stepNoneAfter"), "output", output)}
    </>
  ),
  named: "workflow.calibration.stepNamed",
  empty: "workflow.calibration.stepEmpty",
};

/** Whether the ledger observed the outcome of at least one of the step's decisions. */
export function isMeasured(
  calibration: MeasuredDecisions | undefined,
): boolean {
  return (calibration?.questions ?? []).some(
    (question) => question.observed > 0,
  );
}

/** What a threshold on the probability is worth: a guess, until the ledger has observed an outcome. */
export function ProbabilityNote({
  calibration,
}: {
  calibration: MeasuredDecisions | undefined;
}) {
  const { t } = useMessages();
  return (
    <>
      {isMeasured(calibration)
        ? t("workflow.calibration.measured")
        : t("workflow.calibration.guess")}
    </>
  );
}

/** The point the API measured at a threshold, or the nearest one below it when the workflow's lies between two. */
function pointAt(question: QuestionCalibration, value: number) {
  const points = [...(question.thresholds ?? [])].sort(
    (a, b) => a.threshold - b.threshold,
  );
  const exact = points.find(
    (point) => Math.abs(point.threshold - value) < 1e-9,
  );
  if (exact) return { point: exact, exact: true };
  const below = points.filter((point) => point.threshold < value).at(-1);
  return below ? { point: below, exact: false } : null;
}

/** Who gave the probability: the decision model and its version, or the agent that declared it. */
function whoAnswered(question: QuestionCalibration, t: Translate): string {
  const version = question.model_version ? ` (${question.model_version})` : "";
  return question.source === "agent"
    ? t("workflow.calibration.declaredBy", { model: question.model, version })
    : t("workflow.calibration.answeredBy", { model: question.model, version });
}

/** What the threshold in force keeps (the workflow's, or the routing's), and how it compares with the suggested one. */
function WorkflowThreshold({
  question,
  value,
  wording,
}: {
  question: QuestionCalibration;
  value: number | undefined;
  wording: ThresholdWording;
}) {
  const { t } = useMessages();
  const output = <code>{`${question.question}${CONFIDENCE_SUFFIX}`}</code>;
  if (value === undefined)
    return <p className="text-ink-muted">{wording.none(output, t)}</p>;
  const measured = pointAt(question, value);
  const suggested =
    typeof question.suggested_threshold === "number"
      ? question.suggested_threshold
      : null;
  return (
    <>
      <p data-testid={`workflow-threshold-${question.question}`}>
        {wording.lets(output, threshold(value), t)}
        {measured && measured.point.count > 0 ? (
          <>
            {measured.exact
              ? ": "
              : t("workflow.calibration.measuredAt", {
                  threshold: threshold(measured.point.threshold),
                })}
            {t("workflow.calibration.reach", {
              coverage: percent(measured.point.coverage),
              count: measured.point.count,
              accuracy: percent(measured.point.accuracy),
            })}
          </>
        ) : (
          t("workflow.calibration.noneReach")
        )}
      </p>
      {suggested !== null && value < suggested - 1e-9 && (
        <p
          className="font-medium text-retrying-ink"
          data-testid={`threshold-below-${question.question}`}
        >
          {t("workflow.calibration.below", {
            named: t(wording.named),
            value: threshold(value),
            suggested: threshold(suggested),
          })}
        </p>
      )}
    </>
  );
}

/** Ten bins: what the model said (mean probability) against how often it was right — a table a screen reader reads. */
function Reliability({ question }: { question: QuestionCalibration }) {
  const { t } = useMessages();
  const bins = question.bins ?? [];
  if (bins.length === 0) return null;
  return (
    <div className="overflow-x-auto">
      <table
        className="text-xs"
        aria-label={t("workflow.calibration.reliability", {
          question: question.question,
        })}
      >
        <thead>
          <tr>
            <th className="pr-3 text-left font-medium text-ink-muted">
              {t("workflow.calibration.probability")}
            </th>
            <th className="pr-3 text-right font-medium text-ink-muted">
              {t("workflow.calibration.decisions")}
            </th>
            <th className="pr-3 text-right font-medium text-ink-muted">
              {t("workflow.calibration.said")}
            </th>
            <th className="text-left font-medium text-ink-muted">
              {t("workflow.calibration.right")}
            </th>
          </tr>
        </thead>
        <tbody>
          {bins.map((bin) => (
            <tr key={bin.lower}>
              <td className="pr-3 tabular-nums">
                {bin.lower.toFixed(1)}–{bin.upper.toFixed(1)}
              </td>
              <td className="pr-3 text-right tabular-nums">{bin.count}</td>
              <td className="pr-3 text-right tabular-nums">
                {percent(bin.mean_probability)}
              </td>
              <td className="tabular-nums">
                <span className="flex items-center gap-2">
                  <span className="w-10 text-right">
                    {percent(bin.accuracy)}
                  </span>
                  {bin.count > 0 && (
                    <span
                      aria-hidden
                      className="relative block h-2 w-24 rounded-sm bg-surface-muted"
                    >
                      <span
                        className={cn(
                          "absolute inset-y-0 left-0 rounded-sm",
                          HUE_CLASSES[DECISION_HUE].solid,
                        )}
                        style={{
                          width: `${Math.round((bin.accuracy ?? 0) * 100)}%`,
                        }}
                      />
                      <span
                        className="absolute -inset-y-0.5 w-0.5 bg-ink"
                        style={{
                          left: `${Math.round((bin.mean_probability ?? 0) * 100)}%`,
                        }}
                      />
                    </span>
                  )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-ink-muted">{t("workflow.calibration.barNote")}</p>
    </div>
  );
}

/** Why no threshold is suggested: too few observed decisions, said with the count, or the API's own reason. */
export function noSuggestionReason(
  question: QuestionCalibration,
  minObserved: number,
  t: Translate = english,
): string {
  if (question.observed < minObserved)
    return t(
      question.observed === 1
        ? "workflow.calibration.observedOne"
        : "workflow.calibration.observedMany",
      {
        count: question.observed,
        needed: minObserved,
      },
    );
  return question.suggestion_reason ?? t("workflow.calibration.noTarget");
}

function QuestionCard({
  question,
  target,
  minObserved,
  workflowThreshold,
  wording,
}: {
  question: QuestionCalibration;
  target: number;
  minObserved: number;
  workflowThreshold: number | undefined;
  wording: ThresholdWording;
}) {
  const { t } = useMessages();
  return (
    <section
      aria-label={t("workflow.calibration.of", {
        question: question.question,
        who: whoAnswered(question, t),
      })}
      className="space-y-1 rounded-md border border-line px-3 py-2"
    >
      <p>
        <code className="text-ink">{question.question}</code>{" "}
        <span className="text-ink-muted">— {whoAnswered(question, t)}</span>
      </p>
      <p data-testid={`calibration-numbers-${question.question}`}>
        {t("workflow.calibration.observed", {
          observed: question.observed,
          count: question.count,
        })}
        {question.observed > 0 &&
          t("workflow.calibration.rightAndError", {
            accuracy: percent(question.accuracy),
            ece:
              question.ece === null || question.ece === undefined
                ? "—"
                : question.ece.toFixed(2),
          })}
      </p>
      {question.suggested_threshold !== null &&
      question.suggested_threshold !== undefined ? (
        <p data-testid={`suggested-threshold-${question.question}`}>
          {withNode(
            t("workflow.calibration.suggested", { target: percent(target) }),
            "threshold",
            <strong>{threshold(question.suggested_threshold)}</strong>,
          )}
        </p>
      ) : (
        <p
          className="text-ink-muted"
          data-testid={`no-suggestion-${question.question}`}
        >
          {t("workflow.calibration.noSuggestion", {
            reason: noSuggestionReason(question, minObserved, t),
          })}
        </p>
      )}
      <WorkflowThreshold
        question={question}
        value={workflowThreshold}
        wording={wording}
      />
      {question.observed > 0 && <Reliability question={question} />}
    </section>
  );
}

/**
 * A decision step's calibration (ADR 0121 §7, S52-06b): for each question, how many decisions the
 * ledger recorded and observed, how often they were right, the expected calibration error, ten
 * reliability bins, what the workflow's own threshold keeps, and the threshold the ledger suggests
 * for the target accuracy — or why it suggests none. Measured, never declared. The routing's
 * calibration (ADR 0123 §4) is the same card, its threshold the project's minimum confidence (`wording`).
 */
export function DecisionCalibration({
  read,
  thresholds,
  wording = STEP_WORDING,
}: {
  read: CalibrationRead;
  thresholds?: Record<string, number>;
  wording?: ThresholdWording;
}) {
  const { t } = useMessages();
  if (!read.data)
    return (
      <ReadState lecture={read} quoi={t("workflow.calibration.readWhat")} />
    );
  const {
    questions = [],
    target_accuracy: target,
    min_observed: minObserved,
  } = read.data;
  if (questions.length === 0)
    return (
      <p className="text-ink-muted" data-testid="calibration-empty">
        {t(wording.empty)}
      </p>
    );
  return (
    <div className="space-y-2" data-testid="decision-calibration">
      {questions.map((question) => (
        <QuestionCard
          key={`${question.question}-${question.source}-${question.model}-${question.model_version ?? ""}`}
          question={question}
          target={target}
          minObserved={minObserved}
          workflowThreshold={thresholds?.[question.question]}
          wording={wording}
        />
      ))}
    </div>
  );
}
