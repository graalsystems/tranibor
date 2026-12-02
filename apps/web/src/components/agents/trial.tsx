// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * "Try it" (S32-03): run the draft once on a sample input, in one project, under a budget capped at
 * 0.50 $, without publishing it. The run is the usual machinery (the orchestrator's `AgentTrial`) on a
 * trial work item the board never lists; this bench starts it, then reads the run until it ends.
 * Also: the draft's eval suite — the cases a publication must pass.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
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
import { useSession } from "@/lib/session";
import type {
  AgentEvalCase,
  AgentEvalResult,
  AgentSpec,
  AgentTrial,
} from "@/lib/types";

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

/** The bench: a project, a sample, a budget — and the run, read until it ends. */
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
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const [project, setProject] = useState("");
  const [title, setTitle] = useState(initialSample?.title ?? "");
  const [body, setBody] = useState(initialSample?.body ?? "");
  const [budget, setBudget] = useState("0.25");
  const [trial, setTrial] = useState<AgentTrial | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = useQuery({
    queryKey: ["run", trial?.run_id],
    queryFn: () => api.run(trial!.run_id),
    enabled: Boolean(trial),
    retry: false,
    refetchInterval: (query) =>
      query.state.data && ENDED.has(query.state.data.status) ? false : 2000,
  });
  const chosen = project || projects.data?.items[0]?.slug || "";

  async function start() {
    setError(null);
    setTrial(null);
    try {
      setTrial(
        await api.startAgentTrial(org, {
          project: chosen,
          spec,
          input: { title, body },
          budget_usd: Math.min(Number(budget) || TRIAL_CAP_USD, TRIAL_CAP_USD),
          agent: agent ?? null,
        }),
      );
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("agents.common.refused"),
      );
    }
  }

  return (
    <section
      className="space-y-3 rounded-md border border-line p-4"
      aria-label={t("agents.trial.tryIt")}
      data-testid="trial-bench"
    >
      <h3 className="text-sm font-semibold">{t("agents.trial.tryIt")}</h3>
      <p className="text-xs text-ink-muted">
        {t("agents.trial.intro", { cap: usd(TRIAL_CAP_USD) })}
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("agents.trial.project")}
          </span>
          <Select value={chosen} onChange={(e) => setProject(e.target.value)}>
            {(projects.data?.items ?? []).map((p) => (
              <option key={p.slug} value={p.slug}>
                {p.name ?? p.slug}
              </option>
            ))}
          </Select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("agents.trial.budget")}
          </span>
          <Input
            type="number"
            min={0.01}
            max={TRIAL_CAP_USD}
            step="0.05"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="text-xs text-ink-muted">
            {t("agents.trial.sampleTitle")}
          </span>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="text-xs text-ink-muted">
            {t("agents.trial.sampleBody")}
          </span>
          <Textarea
            rows={3}
            value={body}
            onChange={(e) => setBody(e.target.value)}
          />
        </label>
      </div>
      <Button onClick={() => void start()} disabled={!chosen || !title}>
        {t("agents.trial.tryIt")}
      </Button>
      {error && <ErrorNote>{error}</ErrorNote>}
      {trial && (
        <div className="space-y-2" data-testid="trial-result" role="status">
          <p className="text-sm">
            {t("agents.trial.run")}{" "}
            <span className="font-mono">{trial.run_id}</span>{" "}
            {t("agents.trial.in")}{" "}
            <span className="font-mono">{trial.project}</span>
            {t("agents.trial.capped", {
              budget: usd(trial.budget_usd),
              status: run.data?.status ?? trial.status,
            })}
            {run.data?.cost_usd != null &&
              t("agents.trial.spent", { cost: usd(run.data.cost_usd) })}
          </p>
          {run.data?.result?.summary && (
            <p className="text-sm">{run.data.result.summary}</p>
          )}
          <EvalResults results={trial.evals ?? []} />
        </div>
      )}
    </section>
  );
}
