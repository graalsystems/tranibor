// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * "Try it" (S32-03): run the draft once on a sample input, in one project, under a budget capped at
 * 0.50 $, without publishing it. The run is the usual machinery (the orchestrator's `AgentTrial`) on a
 * trial work item the board never lists; this bench starts it, then reads the run until it ends.
 * Also: the draft's eval suite — the cases a publication must pass.
 */
import { ProjectPicker } from "@/components/pickers/directory";
import { useLiveProjects } from "@/lib/all-projects";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  ErrorNote,
  Input,
  Select,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { runActivity } from "@/lib/run-activity";
import { useSession } from "@/lib/session";
import type {
  AgentEvalCase,
  AgentEvalResult,
  AgentSpec,
  AgentTrial,
  TrialMessage,
} from "@/lib/types";
import { CALL_STATUS } from "@/components/run-activity";
import { runStatusWord } from "@/lib/statuses";

const TRIAL_CAP_USD = 0.5;
const ENDED = new Set(["succeeded", "failed", "cancelled", "timed_out"]);

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

/** The eval suite of the draft: cases that its instructions, rendered on a sample, must satisfy. */
export function EvalSuiteEditor({
  cases,
  onChange,
}: {
  cases: AgentEvalCase[];
  onChange: (cases: AgentEvalCase[]) => void;
}) {
  const { t } = useMessages();
  const update = (index: number, patch: Partial<AgentEvalCase>) =>
    onChange(cases.map((c, i) => (i === index ? { ...c, ...patch } : c)));
  return (
    <div className="space-y-3" data-testid="eval-suite">
      <p className="text-xs text-ink-muted">{t("agents.evals.intro")}</p>
      {cases.map((c, index) => (
        <div
          key={index}
          className="grid gap-2 rounded border border-line p-3 sm:grid-cols-2"
        >
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.evals.caseName")}
            </span>
            <Input
              value={c.name}
              onChange={(e) => update(index, { name: e.target.value })}
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.evals.caseTitle")}
            </span>
            <Input
              value={c.input?.title ?? ""}
              onChange={(e) =>
                update(index, { input: { ...c.input, title: e.target.value } })
              }
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.evals.mustContain")}
            </span>
            <Textarea
              rows={2}
              defaultValue={(c.must_contain ?? []).join("\n")}
              onChange={(e) =>
                update(index, { must_contain: lines(e.target.value) })
              }
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.evals.mustNotContain")}
            </span>
            <Textarea
              rows={2}
              defaultValue={(c.must_not_contain ?? []).join("\n")}
              onChange={(e) =>
                update(index, { must_not_contain: lines(e.target.value) })
              }
            />
          </label>
          <div className="space-y-2 sm:col-span-2">
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                checked={c.live === true}
                onChange={(e) => update(index, { live: e.target.checked })}
                className="mt-1"
                aria-label={t("agents.evals.liveCase", { name: c.name })}
              />
              <span>
                {t("agents.evals.live")}
                <span className="block text-xs text-ink-muted">
                  {t("agents.evals.liveHint")}
                </span>
              </span>
            </label>
            {c.live === true && (
              <div className="grid gap-2 sm:grid-cols-2">
                <label className="space-y-1">
                  <span className="text-xs text-ink-muted">
                    {t("agents.evals.expected")}
                  </span>
                  <Select
                    value={c.expect_status ?? "done"}
                    onChange={(e) =>
                      update(index, {
                        expect_status: e.target.value as "done" | "blocked",
                      })
                    }
                  >
                    <option value="done">{t("agents.evals.done")}</option>
                    <option value="blocked">{t("agents.evals.blocked")}</option>
                  </Select>
                </label>
                <label className="space-y-1">
                  <span className="text-xs text-ink-muted">
                    {t("agents.evals.maxSpend")}
                  </span>
                  <Input
                    type="number"
                    min={0.01}
                    max={0.5}
                    step="0.05"
                    value={c.max_cost_usd ?? ""}
                    onChange={(e) =>
                      update(index, {
                        max_cost_usd:
                          e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                  />
                </label>
              </div>
            )}
            <Button
              size="sm"
              onClick={() => onChange(cases.filter((_, i) => i !== index))}
            >
              {t("agents.evals.remove")}
              <span className="sr-only"> {c.name}</span>
            </Button>
          </div>
        </div>
      ))}
      <Button
        size="sm"
        onClick={() =>
          onChange([
            ...cases,
            {
              name: `case ${cases.length + 1}`,
              input: { title: "" },
              must_contain: [],
            },
          ])
        }
      >
        {t("agents.evals.add")}
      </Button>
    </div>
  );
}

export function EvalResults({ results }: { results: AgentEvalResult[] }) {
  const { t } = useMessages();
  if (results.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm" aria-label={t("agents.evals.results")}>
      {results.map((r) => (
        <li key={r.name} className="flex flex-wrap items-center gap-2">
          <Badge tone={r.passed ? "succeeded" : "failed"}>
            {r.passed ? t("agents.evals.passed") : t("agents.evals.failed")}
          </Badge>
          <span className="font-mono">{r.name}</span>
          {!r.passed && (
            <span className="text-xs text-ink-muted">
              {r.error ??
                [
                  ...(r.missing ?? []).map((m) =>
                    t("agents.evals.missing", { text: m }),
                  ),
                  ...(r.forbidden ?? []).map((f) =>
                    t("agents.evals.contains", { text: f }),
                  ),
                ].join("; ")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** A conversation's identifier: the API takes a slug of 8 to 63 characters, and only ever sees it as a tag. */
function newConversationId(): string {
  const random = globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `trial-${random}`.toLowerCase();
}

type Turn = { message: string; trial: AgentTrial };

/** What a turn did: the draft's answer once its run ended, the tool calls it made, what it spent. */
function TurnView({ turn, index, onAnswer }: { turn: Turn; index: number; onAnswer: (index: number, answer: string, ended: boolean) => void }) {
  const { t } = useMessages();
  const run = useQuery({
    queryKey: ["run", turn.trial.run_id],
    queryFn: () => api.run(turn.trial.run_id),
    retry: false,
    refetchInterval: (query) => (query.state.data && ENDED.has(query.state.data.status) ? false : 2000),
  });
  const ended = run.data != null && ENDED.has(run.data.status);
  const events = useQuery({
    queryKey: ["run-events", turn.trial.run_id, ended],
    queryFn: () => api.runEvents(turn.trial.run_id),
    enabled: run.data != null,
    retry: false,
    refetchInterval: ended ? false : 4000,
  });
  const calls = events.data ? runActivity(events.data).calls : [];
  const answer = run.data?.result?.summary ?? "";
  // The next turn's history: the parent reads the answer, once the run is over.
  useEffect(() => onAnswer(index, answer, ended), [index, answer, ended, onAnswer]);
  return (
    <li className="space-y-2" data-testid="trial-turn" data-turn={turn.trial.turn ?? index + 1}>
      <p className="ml-auto w-fit max-w-[85%] rounded-md bg-surface-sunken px-3 py-2 text-sm whitespace-pre-wrap" data-testid="trial-message">
        {turn.message}
      </p>
      <div className="max-w-[92%] space-y-2 rounded-md border border-line px-3 py-2" data-testid="trial-result" role="status">
        <p className="text-xs text-ink-muted">
          {t("agents.trial.turnRun", { n: turn.trial.turn ?? index + 1 })}{" "}
          <span className="font-mono">{turn.trial.run_id}</span> {t("agents.trial.in")}{" "}
          <span className="font-mono">{turn.trial.project}</span>
          {t("agents.trial.capped", { budget: usd(turn.trial.budget_usd), status: runStatusWord(run.data?.status ?? turn.trial.status, t) })}
          {run.data?.cost_usd != null && t("agents.trial.spent", { cost: usd(run.data.cost_usd) })}
        </p>
        {answer && <p className="text-sm whitespace-pre-wrap">{answer}</p>}
        {calls.length > 0 && (
          <ul className="space-y-0.5 text-xs text-ink-muted" aria-label={t("agents.trial.toolCalls", { n: turn.trial.turn ?? index + 1 })}>
            {calls.map((call) => (
              <li key={call.id} className="flex flex-wrap items-center gap-2" data-status={call.status}>
                <span className="font-mono">{call.title}</span>
                <span>{t(CALL_STATUS[call.status])}</span>
              </li>
            ))}
          </ul>
        )}
        {(turn.trial.turn ?? 1) === 1 && <EvalResults results={turn.trial.evals ?? []} />}
      </div>
    </li>
  );
}

/** The bench: a project, a conversation with the draft — and, under it, the cap the turns share. */
export function TrialBench({
  spec,
  agent,
  initialSample,
}: {
  spec: AgentSpec;
  agent?: string;
  /** A sample to start from, such as the one a drafted agent came with (S39-05). */
  initialSample?: { title?: string; body?: string };
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const queryClient = useQueryClient();
  const projects = useLiveProjects(org);
  const [project, setProject] = useState("");
  const [title, setTitle] = useState(initialSample?.title ?? "");
  const [body, setBody] = useState(initialSample?.body ?? "");
  const [budget, setBudget] = useState("0.25");
  const [conversation, setConversation] = useState(newConversationId);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [answers, setAnswers] = useState<Record<number, { answer: string; ended: boolean }>>({});
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const chosen = project || projects.data?.[0]?.slug || "";
  const cap = useQuery({
    queryKey: ["trial-conversation", conversation, org],
    queryFn: () => api.agentTrialConversation(org, conversation),
    enabled: turns.length > 0,
    retry: false,
    refetchInterval: (query) => (query.state.data?.turns?.some((turn) => !ENDED.has(turn.status)) ? 3000 : false),
  });
  const last = turns.length > 0 ? turns[turns.length - 1] : undefined;
  const lastEnded = last === undefined || answers[turns.length - 1]?.ended === true;
  const remaining = cap.data?.remaining_usd ?? last?.trial.remaining_usd ?? TRIAL_CAP_USD;
  const spent = cap.data?.committed_usd ?? TRIAL_CAP_USD - remaining;
  const used = turns.length > 0 && remaining <= 0;

  const onAnswer = useCallback(function onAnswer(index: number, answer: string, ended: boolean) {
    setAnswers((all) => {
      const known = all[index];
      return known && known.answer === answer && known.ended === ended ? all : { ...all, [index]: { answer, ended } };
    });
  }, []);

  async function send() {
    setError(null);
    setSending(true);
    const history: TrialMessage[] = turns.flatMap((turn, i) => [
      { role: "user" as const, content: turn.message },
      { role: "agent" as const, content: answers[i]?.answer || t("agents.trial.noAnswer") },
    ]);
    try {
      const trial = await api.startAgentTrial(org, {
        project: chosen,
        spec,
        input: { title: title || "Trial", body },
        budget_usd: Math.min(Number(budget) || TRIAL_CAP_USD, TRIAL_CAP_USD),
        agent: agent ?? null,
        conversation,
        history,
      });
      setTurns((all) => [...all, { message: body || title, trial }]);
      setBody("");
      void queryClient.invalidateQueries({ queryKey: ["trial-conversation", conversation] });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("agents.common.refused"));
    } finally {
      setSending(false);
    }
  }

  function again() {
    setTurns([]);
    setAnswers({});
    setError(null);
    setConversation(newConversationId());
  }

  return (
    <section className="space-y-3 rounded-md border border-line p-4" aria-label={t("agents.trial.tryIt")} data-testid="trial-bench">
      <h3 className="text-sm font-semibold">{t("agents.trial.tryIt")}</h3>
      <p className="text-xs text-ink-muted">
        {t("agents.trial.intro", { cap: usd(TRIAL_CAP_USD) })}
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("agents.trial.project")}</span>
          <ProjectPicker
            org={org}
            always
            aria-label={t("agents.trial.project")}
            disabled={turns.length > 0}
            value={chosen}
            onChange={setProject}
          />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("agents.trial.budget")}</span>
          <Input type="number" min={0.01} max={TRIAL_CAP_USD} step="0.05" value={budget} onChange={(e) => setBudget(e.target.value)} />
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="text-xs text-ink-muted">{t("agents.trial.sampleTitle")}</span>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} disabled={turns.length > 0} />
        </label>
      </div>
      {turns.length > 0 && (
        <ol className="space-y-3" aria-label={t("agents.trial.conversation")} data-testid="trial-conversation">
          {turns.map((turn, index) => (
            <TurnView key={turn.trial.run_id} turn={turn} index={index} onAnswer={onAnswer} />
          ))}
        </ol>
      )}
      {turns.length > 0 && (
        <p className="text-xs text-ink-muted" data-testid="trial-cap" data-remaining={remaining}>
          {t("agents.trial.cap", { spent: usd(spent), cap: usd(TRIAL_CAP_USD), left: usd(remaining) })}
        </p>
      )}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">{turns.length === 0 ? t("agents.trial.sampleBody") : t("agents.trial.yourMessage")}</span>
        <Textarea rows={3} value={body} onChange={(e) => setBody(e.target.value)} disabled={used} />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => void send()} disabled={!chosen || !title || (turns.length > 0 && !body) || used || !lastEnded || sending}>
          {turns.length === 0 ? t("agents.trial.tryIt") : t("agents.trial.send")}
        </Button>
        {turns.length > 0 && (
          <Button size="sm" onClick={again}>
            {t("agents.trial.newConversation")}
          </Button>
        )}
        {!lastEnded && <span className="text-xs text-ink-muted">{t("agents.trial.waiting")}</span>}
        {used && (
          <span className="text-xs text-ink-muted" role="status">
            {t("agents.trial.used")}
          </span>
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}
