// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { DecisionBar } from "@/components/decision-bar";
import { verdictsDe } from "@/components/guarantees";
import { LiveLog } from "@/components/live-log";
import { AgentPlanView } from "@/components/agent-plan";
import { Provenance } from "@/components/provenance";
import { Empty, LEGENDE, EngineSentence } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { duration, relative, shortDate, usd } from "@/lib/format";
import { agentPlan } from "@/lib/agent-plan";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { checkRows } from "@/lib/checks";
import { DELIVERY_FACTS, evidenceValue } from "@/lib/neutral-names";
import { evidenceProvenance } from "@/lib/provenance";
import type { Translate } from "@/lib/next-step";
import { useEventStream } from "@/lib/sse";
import { ModelMark } from "@/components/model-mark";
import { SidePanel } from "@/components/side-panel";
import type { JourneyStep, ProcessStep, RunEventDto } from "@/lib/types";
import { type Step, type StepState, outputsOf } from "./model";
import { runStatusWord } from "@/lib/statuses";

const KIND_LABEL: Record<Step["kind"], MessageKey> = {
  agent: "workflow.stepPanel.kindAgent",
  human: "workflow.stepPanel.kindHuman",
  platform: "workflow.stepPanel.kindPlatform",
  train: "workflow.stepPanel.kindTrain",
  decision: "workflow.stepPanel.kindDecision",
};
/** The width the run view's panel had as a column (26rem): room for a diff and a log. */
const WIDTH = 416;
const RUNNING = new Set(["queued", "running", "waiting", "pending_approval"]);

/**
 * The panel of a journey step (S22-02): what it does, then each of its attempts. For an agent,
 * what it returned, its evidence, its gates, what it touched, its diff and its log, live while it
 * runs. For a person, the request, who decided and why; and, if it is still awaited, what is
 * needed to decide right here. It is the console's side panel (S91-36): over the map, which keeps its width, and
 * closed by a press elsewhere, Escape or its button; a press on another step of the map shows that one instead.
 */
export function StepPanel({
  step,
  state,
  process,
  slug,
  itemId,
  onClose,
  onDecided,
  decisionAnchor,
}: {
  step: Step;
  state: StepState;
  process?: ProcessStep;
  slug: string;
  itemId: string;
  onClose: () => void;
  onDecided?: () => void;
  decisionAnchor?: string;
}) {
  const { t } = useMessages();
  const attempts = state.attempts;
  const [chosen, setChosen] = useState<string | null>(null);
  const attempt = attempts.find((a) => a.id === chosen) ?? attempts.at(-1);
  return (
    <SidePanel
      open
      onClose={onClose}
      testId="journey-panel"
      defaultWidth={WIDTH}
      closeLabel={t("workflow.stepPanel.close")}
      eyebrow={
        <>
          {t(KIND_LABEL[step.kind])}
          {step.actor && step.kind !== "platform" ? ` · ${step.actor}` : ""}
        </>
      }
      title={
        <>
          {step.label} <span className="font-normal text-ink-muted">{step.action}</span>
        </>
      }
    >
      <div className="p-4">
        {/* The step's technical name and its checks are there for who needs them, folded (S55-05). */}
        {
          <details className="text-sm">
            <summary className="cursor-pointer text-ink-muted">
              {t("workflow.stepPanel.whatItDoes")}
            </summary>
            <p className="mt-1 text-xs text-ink-muted">
              {t("workflow.stepPanel.transition")}{" "}
              <span className="font-mono">{step.id}</span>
            </p>
            {step.sentence && (
              <p className="mt-1 text-ink-muted">
                <EngineSentence text={step.sentence} />
              </p>
            )}
            {outputsOf(step) && (
              <p
                className="mt-1 text-xs text-ink-muted"
                data-testid="step-outputs"
              >
                {t("workflow.stepPanel.produces", {
                  outputs: outputsOf(step)!.slice(2),
                })}
              </p>
            )}
            {(process?.gates ?? []).length > 0 && (
              <ul className="mt-1 space-y-0.5 text-xs text-ink-muted">
                {process!.gates!.map((g) => (
                  <li key={g.name}>
                    <span className="font-mono">{g.name}</span> — {g.summary}
                  </li>
                ))}
              </ul>
            )}
          </details>
        }

        {attempts.length === 0 ? (
          <p className="mt-4 text-sm text-ink-muted">
            {state.status === "running"
              ? t("workflow.stepPanel.platformOnIt")
              : state.status === "done"
                ? t("workflow.stepPanel.doneByPlatform")
                : t("workflow.stepPanel.notReached")}
          </p>
        ) : (
          <>
            <div
              className="mt-4 flex flex-wrap gap-1.5"
              role="tablist"
              aria-label={t("workflow.stepPanel.attempts")}
            >
              {attempts.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  role="tab"
                  aria-selected={a.id === attempt?.id}
                  data-testid={`attempt-${a.id}`}
                  onClick={() => setChosen(a.id)}
                  className={cn(
                    "rounded-pill border px-2.5 py-0.5 text-xs pointer-coarse:min-h-11",
                    a.id === attempt?.id
                      ? "border-primary-line bg-primary-subtle text-primary-text"
                      : "border-line text-ink-muted hover:text-ink",
                  )}
                >
                  {t("workflow.stepPanel.attempt", {
                    attempt: a.attempt,
                    status: runStatusWord(a.status, t),
                  })}
                </button>
              ))}
            </div>
            {attempt && (
              <div className="mt-3" role="tabpanel">
                {attempt.kind === "agent" ? (
                  <AgentAttempt attempt={attempt} slug={slug} />
                ) : attempt.kind === "human" ? (
                  <HumanAttempt
                    attempt={attempt}
                    itemId={itemId}
                    onDecided={onDecided}
                    decisionAnchor={decisionAnchor}
                  />
                ) : (
                  <ActionAttempt attempt={attempt} slug={slug} />
                )}
              </div>
            )}
          </>
        )}
      </div>
    </SidePanel>
  );
}

function Facts({ attempt }: { attempt: JourneyStep }) {
  const { t } = useMessages();
  const seconds =
    attempt.started_at && attempt.ended_at
      ? (Date.parse(attempt.ended_at) - Date.parse(attempt.started_at)) / 1000
      : null;
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
      <dt className="text-ink-muted">{t("workflow.stepPanel.status")}</dt>
      <dd
        className={cn(
          attempt.status === "failed" || attempt.status === "rejected"
            ? "text-failed-ink"
            : "text-ink",
        )}
      >
        {runStatusWord(attempt.status, t)}
      </dd>
      <dt className="text-ink-muted">{t("workflow.stepPanel.started")}</dt>
      <dd title={shortDate(attempt.started_at)}>
        {relative(attempt.started_at)}
      </dd>
      {attempt.ended_at && (
        <>
          <dt className="text-ink-muted">{t("workflow.stepPanel.took")}</dt>
          <dd>{duration(seconds)}</dd>
        </>
      )}
      {attempt.model && (
        <>
          <dt className="text-ink-muted">{t("workflow.stepPanel.model")}</dt>
          <dd className="flex items-center gap-1.5 font-mono">
            <ModelMark model={attempt.model} />
            {attempt.model}
          </dd>
        </>
      )}
      {attempt.kind === "agent" && (
        <>
          <dt className="text-ink-muted">{t("workflow.stepPanel.cost")}</dt>
          <dd>{usd(attempt.cost_usd)}</dd>
        </>
      )}
      {attempt.decided_by && (
        <>
          <dt className="text-ink-muted">
            {t("workflow.stepPanel.decidedBy")}
          </dt>
          <dd>{attempt.decided_by}</dd>
        </>
      )}
      {attempt.due_at && !attempt.ended_at && (
        <>
          <dt className="text-ink-muted">{t("workflow.stepPanel.due")}</dt>
          <dd title={shortDate(attempt.due_at)}>{relative(attempt.due_at)}</dd>
        </>
      )}
    </dl>
  );
}

/** The tests' line: ✗ when one failed, ◐ when some could not run here (ADR 0312 §1), ✓ otherwise. */
function testsLine(evidence: Record<string, unknown>, t: Translate): string {
  const run = String(evidenceValue(evidence, "tests_run"));
  const failed = Number(evidenceValue(evidence, "tests_failed") ?? 0);
  const notRun = Number(evidenceValue(evidence, "tests_not_run") ?? 0);
  const mark = failed > 0 ? "✗" : notRun > 0 ? "◐" : "✓";
  const line =
    notRun > 0
      ? t("workflow.stepPanel.testsNotRun", {
          run,
          failed: String(failed),
          notRun: String(notRun),
        })
      : t("workflow.stepPanel.testsRun", { run, failed: String(failed) });
  return `${mark} ${line}`;
}

function EvidenceList({ evidence }: { evidence: Record<string, unknown> }) {
  const { t } = useMessages();
  const factEntries = Object.entries(
    (evidence.facts ?? {}) as Record<string, unknown>,
  ).filter(([k]) => !DELIVERY_FACTS.has(k));
  // What the step checked comes first (ADR 0316); a runner's check replaces its former fact row.
  const checks = checkRows(evidence, t);
  // [label, value, contract field]: the field says, through `measured`, who established it (ADR 0045).
  // The software's measures are named facts too (ADR 0181 C2), shown after the trade's own.
  const rows: [string, string, string][] = [
    ...checks.rows,
    ...factEntries.map(
      ([k, v]) =>
        [
          k.replace(/_/g, " "),
          typeof v === "boolean" ? (v ? "✓" : "✗") : String(v),
          `facts.${k}`,
        ] as [string, string, string],
    ),
    ...(typeof evidenceValue(evidence, "tests_run") === "number" &&
    !checks.shown.has("tests")
      ? [
          [
            t("workflow.stepPanel.tests"),
            testsLine(evidence, t),
            "facts.tests_run",
          ] as [string, string, string],
        ]
      : []),
    ...(["lint", "typecheck", "security_scan"] as const)
      .filter((k) => evidenceValue(evidence, k) && !checks.shown.has(k))
      .map(
        (k) =>
          [
            k.replace(/_/g, " "),
            String(evidenceValue(evidence, k)),
            `facts.${k}`,
          ] as [string, string, string],
      ),
    ...(typeof evidenceValue(evidence, "coverage_delta") === "number"
      ? [
          [
            t("workflow.stepPanel.coverage"),
            `${Number(evidenceValue(evidence, "coverage_delta")) > 0 ? "+" : ""}${evidenceValue(evidence, "coverage_delta")}`,
            "facts.coverage_delta",
          ] as [string, string, string],
        ]
      : []),
  ];
  if (rows.length === 0) return null;
  const measured = Array.isArray(evidence.measured)
    ? { measured: evidence.measured.map(String) }
    : undefined;
  return (
    <ul
      className="flex flex-wrap gap-1.5 text-xs"
      aria-label={t("workflow.stepPanel.evidence")}
    >
      {rows.map(([name, value, key]) => (
        <li
          key={key}
          className="flex items-baseline gap-1.5 border border-line px-1.5 py-0.5"
        >
          <span className="text-ink-muted">{name}</span> {value}
          <Provenance de={evidenceProvenance(measured, key)} />
        </li>
      ))}
    </ul>
  );
}

function AgentAttempt({
  attempt,
  slug,
}: {
  attempt: JourneyStep;
  slug: string;
}) {
  const { t } = useMessages();
  const [view, setView] = useState<"actions" | "log">("actions");
  const running = RUNNING.has(attempt.status) && !attempt.ended_at;
  const stored = useQuery({
    queryKey: ["run-events", attempt.id],
    queryFn: () => api.runEvents(attempt.id),
  });
  const live = useEventStream<RunEventDto>({
    path: `/runs/${attempt.id}/events`,
    enabled: running,
    mockEvents: () =>
      import("@/mocks/data").then((fixtures) => fixtures.runEvents),
  });
  const events = dedupe([...(stored.data ?? []), ...live.events]);
  return (
    <div className="space-y-3">
      <Facts attempt={attempt} />
      {attempt.summary && (
        <p className="text-sm text-ink">
          {attempt.summary} <Provenance de="declared" />
        </p>
      )}
      {attempt.verdict && (
        <p
          className={cn(
            "text-sm font-medium",
            attempt.verdict === "approve"
              ? "text-succeeded-ink"
              : "text-retrying-ink",
          )}
        >
          {t("workflow.stepPanel.verdict", {
            verdict: attempt.verdict.replace(/_/g, " "),
          })}{" "}
          <Provenance de="declared" />
        </p>
      )}
      <EvidenceList
        evidence={(attempt.evidence ?? {}) as Record<string, unknown>}
      />
      <div
        className="flex gap-4 border-b border-line text-sm"
        role="tablist"
        aria-label={t("workflow.stepPanel.agentDid")}
      >
        {(
          [
            ["actions", t("workflow.stepPanel.whatItDid")],
            [
              "log",
              running
                ? t("workflow.stepPanel.logLive")
                : t("workflow.stepPanel.log"),
            ],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={view === key}
            onClick={() => setView(key)}
            className={cn(
              "-mb-px border-b-2 py-1.5",
              view === key
                ? "border-primary font-medium text-ink"
                : "border-transparent text-ink-muted hover:text-ink",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      {view === "actions" ? (
        <WhatItDid runId={attempt.id} events={events} />
      ) : (
        <LiveLog events={events} height={320} />
      )}
      <Link
        href={`/p/${slug}/runs/${attempt.id}`}
        className="inline-block text-sm"
      >
        {t("workflow.stepPanel.openRun")}
      </Link>
    </div>
  );
}

/** What the agent did: its gates, what it touched (refusals first), the files it changed. */
function WhatItDid({
  runId,
  events,
}: {
  runId: string;
  events: RunEventDto[];
}) {
  const { t } = useMessages();
  const access = useQuery({
    queryKey: ["run-access", runId],
    queryFn: () => api.runAccess(runId),
  });
  const diff = useQuery({
    queryKey: ["run-diff", runId],
    queryFn: () => api.runDiff(runId),
  });
  const gates = verdictsDe(events);
  const rows = access.data?.access ?? [];
  const files = diff.data?.files ?? [];
  const plan = agentPlan(events);
  return (
    <div className="space-y-3 text-sm" data-testid="what-it-did">
      {plan && (
        <section>
          <h4 className={cn(LEGENDE, "mb-1")}>
            {t("workflow.stepPanel.agentPlan")}
          </h4>
          <AgentPlanView plan={plan} />
        </section>
      )}
      <section>
        <h4 className={LEGENDE}>{t("workflow.stepPanel.gates")}</h4>
        {gates.length === 0 ? (
          <p className="text-xs text-ink-muted">
            {t("workflow.stepPanel.noGate")}
          </p>
        ) : (
          <ul className="space-y-0.5">
            {gates.map((g, i) => (
              <li key={`${g.name}-${i}`} className="flex gap-2 text-xs">
                <span
                  className={
                    g.pending
                      ? "text-waiting-ink"
                      : g.passed
                        ? "text-succeeded-ink"
                        : "text-failed-ink"
                  }
                  aria-label={
                    g.pending
                      ? t("workflow.stepPanel.pending")
                      : g.passed
                        ? t("workflow.stepPanel.passed")
                        : t("workflow.stepPanel.refused")
                  }
                >
                  {g.pending ? "…" : g.passed ? "✓" : "✗"}
                </span>
                <span>
                  <span className="font-mono">{g.name}</span>
                  {g.detail && (
                    <span className="text-ink-muted"> — {g.detail}</span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h4 className={LEGENDE}>
          {t("workflow.stepPanel.access")}{" "}
          {access.data
            ? t("workflow.stepPanel.accessCounts", {
                events: access.data.events,
                refusals: access.data.refusals,
              })
            : ""}
        </h4>
        {rows.length === 0 ? (
          <p className="text-xs text-ink-muted">
            {t("workflow.stepPanel.noAccess")}
          </p>
        ) : (
          <ul className="space-y-0.5 text-xs">
            {[...rows]
              .sort((a, b) => b.refusals - a.refusals)
              .map((l) => (
                <li
                  key={`${l.nature}:${l.target}`}
                  className={cn(
                    "flex gap-2",
                    l.refusals > 0 && "text-failed-ink",
                  )}
                >
                  <span className="w-14 shrink-0 text-ink-muted">
                    {l.nature}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block break-all font-mono">
                      {l.target}
                    </span>
                    {l.refusals > 0 && (
                      <span className="block">
                        {l.reasons?.length
                          ? t("workflow.stepPanel.refusedWhy", {
                              reasons: l.reasons.join(" · "),
                            })
                          : t("workflow.stepPanel.refused")}
                      </span>
                    )}
                  </span>
                </li>
              ))}
          </ul>
        )}
      </section>
      <section>
        <h4 className={LEGENDE}>
          {t("workflow.stepPanel.filesChanged")}{" "}
          {diff.data ? `· +${diff.data.additions} −${diff.data.deletions}` : ""}
        </h4>
        {files.length === 0 ? (
          <Empty>{t("workflow.stepPanel.noFile")}</Empty>
        ) : (
          <ul className="space-y-0.5 text-xs">
            {files.map((f) => (
              <li key={f.path} className="flex gap-2">
                <span className="min-w-0 flex-1 break-all font-mono">
                  {f.path}
                </span>
                <span className="text-succeeded-ink">+{f.additions}</span>
                <span className="text-failed-ink">−{f.deletions}</span>
                {f.in_scope === false && (
                  <span className="text-failed-ink">
                    {t("workflow.stepPanel.outOfScope")}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function HumanAttempt({
  attempt,
  itemId,
  onDecided,
  decisionAnchor,
}: {
  attempt: JourneyStep;
  itemId: string;
  onDecided?: () => void;
  decisionAnchor?: string;
}) {
  const { t } = useMessages();
  const awaited = attempt.status === "waiting";
  return (
    <div className="space-y-3">
      <Facts attempt={attempt} />
      {attempt.summary && <p className="text-sm text-ink">{attempt.summary}</p>}
      {awaited && decisionAnchor ? (
        // One place to decide (S55-05): the page shows the decision with what the agent proposes.
        <p
          className="border border-line border-l-2 border-l-waiting p-3 text-sm"
          data-testid="decision-elsewhere"
        >
          {t("workflow.stepPanel.decisionElsewhere")}{" "}
          <a href={`#${decisionAnchor}`}>
            {t("workflow.stepPanel.goToDecision")}
          </a>
        </p>
      ) : awaited ? (
        <div className="border border-line border-l-2 border-l-waiting p-3">
          <p className={cn(LEGENDE, "mb-2")}>
            {t("workflow.stepPanel.decideHere")}
          </p>
          <DecisionBar
            itemId={itemId}
            kind={attempt.role ?? "approval"}
            onDone={onDecided}
          />
        </div>
      ) : (
        <p
          className={cn(
            "text-sm",
            attempt.status === "rejected"
              ? "text-failed-ink"
              : "text-succeeded-ink",
          )}
        >
          {runStatusWord(attempt.status, t)}
          {attempt.decided_by
            ? t("workflow.stepPanel.by", { who: attempt.decided_by })
            : ""}
          {attempt.ended_at ? `, ${relative(attempt.ended_at)}` : ""}
        </p>
      )}
    </div>
  );
}

function ActionAttempt({
  attempt,
  slug,
}: {
  attempt: JourneyStep;
  slug: string;
}) {
  const { t } = useMessages();
  const train = attempt.actor === "release_train";
  return (
    <div className="space-y-3">
      <Facts attempt={attempt} />
      {attempt.summary && <p className="text-sm text-ink">{attempt.summary}</p>}
      {/* A train's departure is read from the journey alone: the release train was removed (ADR 0302). */}
      {!train && (
        <Link
          href={`/p/${slug}/actions/${attempt.id}`}
          className="inline-block text-sm"
        >
          {t("workflow.stepPanel.openAction")}
        </Link>
      )}
    </div>
  );
}

function dedupe(events: RunEventDto[]): RunEventDto[] {
  const seen = new Map<number, RunEventDto>();
  for (const e of events) seen.set(e.seq, e);
  return [...seen.values()].sort((a, b) => a.seq - b.seq);
}
