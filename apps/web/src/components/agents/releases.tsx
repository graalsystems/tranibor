// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useAllProjects } from "@/lib/all-projects";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ChannelBadges, RevisionChannels } from "@/components/agents/channels";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  Disclosure,
  Drawer,
  Empty,
  ErrorNote,
  Field,
  Input,
  Select,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  type Tone,
} from "@/components/ui";
import { api } from "@/lib/api";
import { percent, relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { useSession } from "@/lib/session";
import type {
  Agent,
  AgentChannelStats,
  AgentRelease,
  AgentReleaseCheck,
  AgentReleasePolicy,
  AgentVersion,
} from "@/lib/types";
import type { Translate } from "./registry";
import { runStatusWord } from "@/lib/statuses";

/**
 * The lifecycle of an agent's revisions (S40-02, ADR 0071): eval, testing, production. A revision is a
 * version that never changes; production and testing each point at one. The server decides what is
 * allowed (`can.release`, the checks, the sign-in age): this file shows its answers and never guesses.
 */

/** Everything a release changes: what the page reads has to be read again. */
function useRefresh(org: string, slug: string) {
  const client = useQueryClient();
  return async () => {
    await Promise.all(
      [
        ["agent", org, slug],
        ["agents", org],
        ["agent-releases", org, slug],
        ["agent-exposure", org, slug],
        ["agent-readiness", org, slug],
        ["agent-metrics", org, slug],
        ["agent-releases-pending", org],
      ].map((queryKey) => client.invalidateQueries({ queryKey })),
    );
  };
}

/** The revisions a rollback may go back to: those that were in production before (the history says). */
export function rollbackTargets(
  agent: Pick<Agent, "stable_version" | "versions">,
  history: AgentRelease[],
): number[] {
  const done = history.filter(
    (r) => r.channel === "stable" && r.status === "done" && r.version != null,
  );
  const baseline = Math.max(
    0,
    ...done.filter((r) => r.kind === "baseline").map((r) => r.version ?? 0),
  );
  const seen = new Set(done.map((r) => r.version as number));
  return (agent.versions ?? [])
    .map((v) => v.version)
    .filter((v) => v !== agent.stable_version && (seen.has(v) || v <= baseline))
    .sort((a, b) => b - a);
}

/** The latest revision that sits in no channel and is newer than production: the one to send to testing. */
export function unreleasedRevision(
  agent: Pick<Agent, "stable_version" | "versions">,
): AgentVersion | undefined {
  const latest = [...(agent.versions ?? [])].sort(
    (a, b) => b.version - a.version,
  )[0];
  if (!latest || (latest.channels ?? []).length > 0) return undefined;
  if (agent.stable_version != null && latest.version <= agent.stable_version)
    return undefined;
  return latest;
}

const CHECK_LABEL: Record<string, MessageKey> = {
  eval_suite: "agents.releases.check.evalSuite",
  conversation_suite: "agents.releases.check.conversationSuite",
  newer_than_production: "agents.releases.check.newer",
  is_candidate: "agents.releases.check.isCandidate",
  candidate_runs: "agents.releases.check.candidateRuns",
  candidate_success_rate: "agents.releases.check.successRate",
  soak: "agents.releases.check.soak",
  previously_in_production: "agents.releases.check.previously",
  human_session: "agents.releases.check.humanSession",
  fresh_authentication: "agents.releases.check.freshAuth",
  live_eval: "agents.releases.check.liveEval",
  approvals: "agents.releases.check.approvals",
};

/** A check's name in words; a check this console does not know is shown by its name. */
const checkLabel = (name: string, t: Translate): string =>
  name in CHECK_LABEL ? t(CHECK_LABEL[name]!) : name;

function checkMark(check: AgentReleaseCheck): {
  mark: string;
  word: MessageKey;
  tone: Tone;
} {
  if (check.passed === true)
    return { mark: "✓", word: "agents.releases.passes", tone: "ok" };
  if (check.passed === false)
    return {
      mark: "✗",
      word:
        check.required === false
          ? "agents.releases.notRequired"
          : "agents.releases.fails",
      tone: "danger",
    };
  return { mark: "—", word: "agents.releases.notApplicable", tone: "neutral" };
}

export function CheckList({ checks }: { checks: AgentReleaseCheck[] }) {
  const { t } = useMessages();
  return (
    <ul
      className="space-y-1.5 text-sm"
      aria-label={t("agents.releases.checks")}
      data-testid="checks"
    >
      {checks.map((check) => {
        const { mark, word, tone } = checkMark(check);
        return (
          <li
            key={check.name}
            className="flex gap-2"
            data-check={check.name}
            data-passed={String(check.passed)}
          >
            <Badge tone={tone} dot={false} aria-hidden>
              {mark}
            </Badge>
            <span>
              <span className="font-medium">{checkLabel(check.name, t)}</span>
              <span className="sr-only"> {t(word)}</span>
              {check.detail && (
                <span className="block text-xs text-ink-muted">
                  {check.detail}
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * The live evaluation of a revision (S40-02d): its `live` eval cases, run as capped trials in a project, scored
 * from what the runs produced. Says the most it may spend before it starts; "not run" is never "passed".
 */
export function LiveEvaluation({
  org,
  agent,
  version,
}: {
  org: string;
  agent: Agent;
  version: number;
}) {
  const { t } = useMessages();
  const refresh = useRefresh(org, agent.slug);
  const client = useQueryClient();
  const spec = (agent.versions ?? []).find((v) => v.version === version)?.spec;
  const cases = (spec?.evals ?? []).filter((c) => c.live === true);
  const projects = useAllProjects(org, cases.length > 0);
  // Newest first: the first page holds the latest evaluation and the running ones, which is all this card reads.
  const evaluations = useQuery({
    queryKey: ["agent-evaluations", org, agent.slug, version],
    queryFn: () =>
      api.agentEvaluations(org, agent.slug, version, { limit: 50 }),
    enabled: cases.length > 0,
    refetchInterval: (query) =>
      (query.state.data?.items ?? []).some((e) => e.status === "running")
        ? 5000
        : false,
  });
  const [project, setProject] = useState("");
  const [error, setError] = useState<string | null>(null);
  if (cases.length === 0) return null;
  const chosen = project || (projects.data ?? [])[0]?.slug || "";
  const estimate = cases.reduce(
    (total, c) => total + Math.min(0.5, c.max_cost_usd ?? 0.25),
    0,
  );
  const latest = (evaluations.data?.items ?? [])[0];
  const locked = agent.can?.release === false;
  async function start() {
    setError(null);
    try {
      await api.startAgentEvaluation(org, agent.slug, version, chosen);
      await client.invalidateQueries({
        queryKey: ["agent-evaluations", org, agent.slug, version],
      });
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }
  return (
    <div
      className="space-y-2 rounded border border-line p-3"
      data-testid="live-evaluation"
    >
      <p className="text-xs text-ink-muted">
        {cases.length === 1
          ? t("agents.releases.liveCasesOne")
          : t("agents.releases.liveCasesMany", { count: cases.length })}{" "}
        <span data-testid="live-estimate">{`$${estimate.toFixed(2)}`}</span>{" "}
        {t("agents.releases.inAll")}
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <Field label={t("agents.trial.project")}>
          {(props) => (
            <ProjectPicker
              {...props}
              org={org}
              always
              value={chosen}
              onChange={setProject}
            />
          )}
        </Field>
        <Button
          size="sm"
          disabled={locked || !chosen}
          onClick={() => void start()}
        >
          {t("agents.releases.runLive")}
        </Button>
      </div>
      {latest && (
        <p className="text-xs" data-testid="live-score">
          <Badge
            tone={
              latest.status === "passed"
                ? "ok"
                : latest.status === "failed"
                  ? "danger"
                  : "neutral"
            }
          >
            {runStatusWord(latest.status, t)}
          </Badge>{" "}
          {latest.score != null
            ? t("agents.releases.score", { score: percent(latest.score) })
            : latest.status === "not_run"
              ? t("agents.releases.couldNotRun")
              : t("agents.releases.running")}
          {latest.model_changed && (
            <Badge tone="neutral">{t("agents.releases.otherModel")}</Badge>
          )}
          {(latest.cases ?? [])
            .filter((c) => c.status === "failed")
            .map(
              (c) =>
                ` — ${c.name}: ${c.reason ?? t("agents.releases.failedWord")}`,
            )}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

function stepUpMinutes(agent: Agent): number {
  return agent.release_policy?.stable?.step_up_minutes ?? 10;
}

/** What blocks the click: the required checks about the revision. A stale sign-in does not — the click asks for a new one. */
export function blockers(checks: AgentReleaseCheck[]): AgentReleaseCheck[] {
  return checks.filter(
    (c) =>
      c.required !== false &&
      c.passed !== true &&
      c.name !== "fresh_authentication",
  );
}

function StatsLine({
  channel,
  stats,
  testid,
}: {
  channel: "testing" | "production";
  stats: AgentChannelStats | null | undefined;
  testid?: string;
}) {
  const { t } = useMessages();
  if (!stats) return null;
  const label =
    channel === "testing"
      ? t("agents.channels.testingWord")
      : t("agents.channels.productionWord");
  return (
    <p
      className="text-xs text-ink-muted"
      data-testid={testid ?? `stats-${channel}`}
    >
      {(stats.runs ?? 0) === 1
        ? t("agents.releases.statsOne", { label })
        : t("agents.releases.statsMany", { label, count: stats.runs ?? 0 })}
      {stats.success_rate != null
        ? t("agents.releases.succeeded", { rate: percent(stats.success_rate) })
        : ""}
    </p>
  );
}

/** The checklist before a release to production (or a rollback), then the release itself. */
export function ReadinessDialog({
  org,
  agent,
  version,
  open,
  onClose,
}: {
  org: string;
  agent: Agent;
  version: number;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const refresh = useRefresh(org, agent.slug);
  const readiness = useQuery({
    queryKey: ["agent-readiness", org, agent.slug, version, "stable"],
    queryFn: () =>
      api.agentReleaseReadiness(org, agent.slug, version, "stable"),
    enabled: open,
    // The checklist is read afresh each time it is opened: two runs may have finished since.
    staleTime: 0,
    refetchOnMount: "always",
  });
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const r = readiness.data;
  const blocking = r ? blockers(r.checks ?? []) : [];
  const stale = (r?.checks ?? []).some(
    (c) => c.name === "fresh_authentication" && c.passed === false,
  );
  const approvals = agent.release_policy?.stable?.approvals ?? 0;
  const rollback = r?.kind === "rollback";
  const waits = !rollback && approvals > 0;
  const verb = rollback
    ? t("agents.releases.rollBackTo", { version })
    : waits
      ? t("agents.releases.askApproval")
      : t("agents.releases.releaseProduction");

  async function release() {
    setError(null);
    setBusy(true);
    try {
      const made = await api.releaseAgentVersion(org, agent.slug, {
        channel: "stable",
        version,
        reason: reason.trim() || null,
      });
      setDone(
        made.status === "pending_approval"
          ? made.approvals_required === 1
            ? t("agents.releases.waitsOne", {
                version,
                stable: agent.stable_version ?? "",
              })
            : t("agents.releases.waitsMany", {
                version,
                count: made.approvals_required ?? 0,
                stable: agent.stable_version ?? "",
              })
          : t("agents.releases.inProduction", { version }),
      );
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        rollback
          ? t("agents.releases.rollBackTo", { version })
          : t("agents.releases.releaseTitle", { version })
      }
    >
      <div className="space-y-4">
        {!r ? (
          <p className="text-sm text-ink-muted">
            {readiness.error
              ? String(readiness.error)
              : t("agents.releases.checking")}
          </p>
        ) : (
          <>
            <CheckList checks={r.checks ?? []} />
            <div className="space-y-1">
              <StatsLine channel="testing" stats={r.candidate} />
              <StatsLine channel="production" stats={r.production} />
            </div>
            {agent.scope !== "personal" && (
              <p className="text-sm text-ink-muted" data-testid="needs-sign-in">
                {stale
                  ? t("agents.releases.signInStale", {
                      minutes: stepUpMinutes(agent),
                    })
                  : t("agents.releases.signIn", {
                      minutes: stepUpMinutes(agent),
                    })}
              </p>
            )}
            {waits && (
              <p
                className="text-sm text-ink-muted"
                data-testid="needs-approvals"
              >
                {approvals === 1
                  ? t("agents.releases.needsOne")
                  : t("agents.releases.needsMany", { count: approvals })}
              </p>
            )}
            {blocking.length > 0 && (
              <Alert tone="warn" title={t("agents.releases.notReady")}>
                {blocking.map((c) => checkLabel(c.name, t)).join(", ")}.
              </Alert>
            )}
            <Field
              label={t("agents.releases.reason")}
              hint={t("agents.releases.reasonHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  maxLength={500}
                />
              )}
            </Field>
            <div className="flex gap-2">
              <Button
                tone="primary"
                disabled={busy || blocking.length > 0 || done != null}
                onClick={() => void release()}
              >
                {verb}
              </Button>
              <Button onClick={onClose}>
                {done ? t("agents.releases.close") : t("agents.common.cancel")}
              </Button>
            </div>
          </>
        )}
        {done && <p role="status">{done}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Drawer>
  );
}

/** The sentence under a disabled control: the server's own words, never a guess from roles. */
function WhyNot({ agent, id }: { agent: Agent; id: string }) {
  const { t } = useMessages();
  if (agent.can?.release !== false) return null;
  return (
    <p
      id={id}
      className="text-xs text-ink-muted"
      data-testid="release-cannot-reason"
    >
      {agent.cannot_reason ?? t("agents.releases.mayNotRelease")}
    </p>
  );
}

function Who({
  exposure,
  agent,
}: {
  exposure: Awaited<ReturnType<typeof api.agentExposure>> | undefined;
  agent: Agent;
}) {
  const { t } = useMessages();
  const following = (exposure?.projects ?? []).filter(
    (p) => p.channel === "candidate",
  );
  return (
    <ul
      className="space-y-1 text-xs text-ink-muted"
      data-testid="who-gets-testing"
    >
      {following.map((p) => (
        <li key={p.project}>
          {p.project} —{" "}
          {p.source === "project_channel"
            ? t("agents.releases.followsTesting")
            : t("agents.releases.pinnedTesting")}
        </li>
      ))}
      <li>
        {(agent.candidate_percent ?? 0) > 0
          ? t("agents.releases.share", {
              percent: agent.candidate_percent ?? 0,
            })
          : t("agents.releases.noShare")}
      </li>
    </ul>
  );
}

/** Three cards: the revision not in a channel yet, testing, production. */
export function ReleasePipeline({
  org,
  agent,
  history,
}: {
  org: string;
  agent: Agent;
  history: AgentRelease[];
}) {
  const { t } = useMessages();
  const refresh = useRefresh(org, agent.slug);
  const locked = agent.can?.release === false;
  const whyId = `why-${agent.slug}`;
  const exposure = useQuery({
    queryKey: ["agent-exposure", org, agent.slug],
    queryFn: () => api.agentExposure(org, agent.slug),
  });
  const metrics = useQuery({
    queryKey: ["agent-metrics", org, agent.slug],
    queryFn: () => api.agentMetrics(org, agent.slug),
  });
  const fresh = unreleasedRevision(agent);
  const candidate = agent.candidate_version ?? null;
  const readyForTesting = useQuery({
    queryKey: ["agent-readiness", org, agent.slug, fresh?.version, "candidate"],
    queryFn: () =>
      api.agentReleaseReadiness(org, agent.slug, fresh!.version, "candidate"),
    enabled: fresh != null,
  });
  const forProduction = useQuery({
    queryKey: ["agent-readiness", org, agent.slug, candidate, "stable"],
    queryFn: () =>
      api.agentReleaseReadiness(org, agent.slug, candidate!, "stable"),
    enabled: candidate != null,
  });
  const [share, setShare] = useState(10);
  const [newShare, setNewShare] = useState<number | null>(null);
  const [promoting, setPromoting] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rollbackTo, setRollbackTo] = useState("");
  const targets = rollbackTargets(agent, history);
  const lastStable = history.find(
    (r) =>
      r.channel === "stable" &&
      r.status === "done" &&
      r.version === agent.stable_version,
  );
  const byVersion = new Map(
    (metrics.data?.by_version ?? []).map((v) => [v.version, v]),
  );
  const pending = agent.pending_release ?? null;

  async function act(
    body: Parameters<typeof api.releaseAgentVersion>[2],
    done: string,
  ) {
    setError(null);
    setMessage(null);
    try {
      await api.releaseAgentVersion(org, agent.slug, body);
      setMessage(done);
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }

  const testingBlockers = blockers(readyForTesting.data?.checks ?? []);
  const evalCheck = (readyForTesting.data?.checks ?? []).find(
    (c) => c.name === "eval_suite",
  );

  return (
    <div className="space-y-3" data-testid="release-pipeline">
      <div className="grid gap-4 lg:grid-cols-3">
        <Card
          title={t("agents.history.revisions")}
          eyebrow={t("agents.releases.eval")}
        >
          <div className="space-y-3 text-sm">
            {fresh ? (
              <>
                <p>
                  <span className="font-mono">v{fresh.version}</span>{" "}
                  {t("agents.releases.inNoChannel")}
                  {fresh.created_by
                    ? t("agents.releases.byWho", { who: fresh.created_by })
                    : ""}
                  .
                </p>
                {evalCheck && (
                  <p className="text-xs" data-testid="revision-eval">
                    <Badge
                      tone={evalCheck.passed ? "ok" : "danger"}
                      dot={false}
                    >
                      {evalCheck.passed ? "✓" : "✗"}
                    </Badge>{" "}
                    {evalCheck.passed
                      ? t("agents.releases.evalPasses")
                      : t("agents.releases.evalFails")}
                    {evalCheck.detail ? ` ${evalCheck.detail}.` : ""}
                  </p>
                )}
                <LiveEvaluation
                  org={org}
                  agent={agent}
                  version={fresh.version}
                />
                <Field
                  label={t("agents.releases.shareLabel", { share })}
                  hint={t("agents.releases.shareHint")}
                >
                  {(props) => (
                    <input
                      {...props}
                      type="range"
                      min={0}
                      max={100}
                      step={5}
                      value={share}
                      onChange={(e) => setShare(Number(e.target.value))}
                      className="w-full"
                    />
                  )}
                </Field>
                <Button
                  tone="primary"
                  disabled={locked || testingBlockers.length > 0}
                  aria-describedby={locked ? whyId : undefined}
                  onClick={() =>
                    void act(
                      {
                        channel: "candidate",
                        version: fresh.version,
                        percent: share,
                      },
                      t("agents.releases.inTesting", {
                        version: fresh.version,
                        share,
                      }),
                    )
                  }
                >
                  {t("agents.releases.sendTesting")}
                </Button>
                {testingBlockers.length > 0 && (
                  <p className="text-xs text-ink-muted" role="status">
                    {t("agents.releases.notReadyList", {
                      checks: testingBlockers
                        .map((c) => c.detail ?? checkLabel(c.name, t))
                        .join("; "),
                    })}
                  </p>
                )}
              </>
            ) : (
              <p className="text-ink-muted">
                {t("agents.releases.everyInChannel")}
              </p>
            )}
            <p className="text-xs text-ink-muted">
              {agent.latest_version === 1
                ? t("agents.releases.revisionsOne", {
                    latest: agent.latest_version,
                  })
                : t("agents.releases.revisionsMany", {
                    count: agent.latest_version,
                    latest: agent.latest_version,
                  })}
            </p>
          </div>
        </Card>

        <Card title={t("agents.channels.testingWord")} eyebrow="Candidate">
          <div className="space-y-3 text-sm" data-testid="testing-card">
            {candidate == null ? (
              <p className="text-ink-muted">
                {t("agents.releases.nothingTesting")}
              </p>
            ) : (
              <>
                <p>
                  <span className="font-mono">v{candidate}</span>
                  {(agent.candidate_percent ?? 0) > 0
                    ? t("agents.releases.ofWorkItems", {
                        percent: agent.candidate_percent ?? 0,
                      })
                    : ""}
                  {agent.candidate_since
                    ? t("agents.releases.since", {
                        when: relative(agent.candidate_since),
                      })
                    : ""}
                </p>
                <Who exposure={exposure.data} agent={agent} />
                <LiveEvaluation org={org} agent={agent} version={candidate} />
                <StatsLine
                  channel="testing"
                  stats={forProduction.data?.candidate}
                />
                <StatsLine
                  channel="production"
                  testid="compare-production"
                  stats={
                    forProduction.data?.production ??
                    byVersionStats(byVersion, agent.stable_version)
                  }
                />
                {newShare == null ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      disabled={locked}
                      aria-describedby={locked ? whyId : undefined}
                      onClick={() => setNewShare(agent.candidate_percent ?? 0)}
                    >
                      {t("agents.releases.changeShare")}
                    </Button>
                    <ConfirmedGesture
                      question={t("agents.releases.withdrawQuestion", {
                        version: candidate,
                      })}
                      confirmer={t("agents.releases.withdraw")}
                      disabled={locked}
                      action={async () => {
                        await api.releaseAgentVersion(org, agent.slug, {
                          channel: "candidate",
                          version: null,
                        });
                        await refresh();
                      }}
                    >
                      {t("agents.releases.withdraw")}
                    </ConfirmedGesture>
                    {pending == null && (
                      <Button
                        size="sm"
                        tone="primary"
                        disabled={locked}
                        aria-describedby={locked ? whyId : undefined}
                        onClick={() => setPromoting(candidate)}
                      >
                        {t("agents.releases.promote")}
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="flex flex-wrap items-end gap-2">
                    <Field
                      label={t("agents.releases.shareShort", {
                        share: newShare,
                      })}
                    >
                      {(props) => (
                        <input
                          {...props}
                          type="range"
                          min={0}
                          max={100}
                          step={5}
                          value={newShare}
                          onChange={(e) => setNewShare(Number(e.target.value))}
                        />
                      )}
                    </Field>
                    <Button
                      size="sm"
                      tone="primary"
                      onClick={() => {
                        void act(
                          {
                            channel: "candidate",
                            version: candidate,
                            percent: newShare,
                          },
                          t("agents.releases.shareIs", {
                            version: candidate,
                            share: newShare,
                          }),
                        );
                        setNewShare(null);
                      }}
                    >
                      {t("agents.releases.applyShare")}
                    </Button>
                    <Button size="sm" onClick={() => setNewShare(null)}>
                      {t("agents.common.cancel")}
                    </Button>
                  </div>
                )}
                {pending != null && (
                  <p className="text-xs text-ink-muted">
                    {t("agents.releases.waitsBelow", {
                      version: pending.version ?? "",
                    })}
                  </p>
                )}
              </>
            )}
          </div>
        </Card>

        <Card title={t("agents.channels.productionWord")} eyebrow="Stable">
          <div className="space-y-3 text-sm" data-testid="production-card">
            {agent.stable_version == null ? (
              <p className="text-ink-muted">{t("agents.releases.noPointer")}</p>
            ) : (
              <>
                <p>
                  <span className="font-mono">v{agent.stable_version}</span>
                  {lastStable?.done_at
                    ? t("agents.releases.since", {
                        when: relative(lastStable.done_at),
                      })
                    : ""}
                  {lastStable?.requested_by
                    ? t("agents.releases.by", { who: lastStable.requested_by })
                    : ""}
                </p>
                <StatsLine
                  channel="production"
                  stats={
                    forProduction.data?.production ??
                    byVersionStats(byVersion, agent.stable_version)
                  }
                />
              </>
            )}
            {targets.length > 0 ? (
              <div className="flex flex-wrap items-end gap-2">
                <Field label={t("agents.releases.rollBackToLabel")}>
                  {(props) => (
                    <Select
                      {...props}
                      value={rollbackTo}
                      onChange={(e) => setRollbackTo(e.target.value)}
                      disabled={locked}
                    >
                      <option value="">—</option>
                      {targets.map((v) => (
                        <option key={v} value={v}>
                          v{v}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Button
                  size="sm"
                  disabled={locked || !rollbackTo}
                  aria-describedby={locked ? whyId : undefined}
                  onClick={() => setPromoting(Number(rollbackTo))}
                >
                  {rollbackTo
                    ? t("agents.releases.rollBackToEllipsis", {
                        version: rollbackTo,
                      })
                    : t("agents.releases.rollBackEllipsis")}
                </Button>
              </div>
            ) : (
              <p className="text-xs text-ink-muted">
                {t("agents.releases.nothingToRollBack")}
              </p>
            )}
          </div>
        </Card>
      </div>
      <WhyNot agent={agent} id={whyId} />
      {message && (
        <p role="status" className="text-sm">
          {message}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {promoting != null && (
        <ReadinessDialog
          key={promoting}
          org={org}
          agent={agent}
          version={promoting}
          open
          onClose={() => setPromoting(null)}
        />
      )}
    </div>
  );
}

function byVersionStats(
  map: Map<
    number,
    {
      runs?: number;
      succeeded?: number;
      failed?: number;
      success_rate?: number | null;
    }
  >,
  version: number | null | undefined,
): AgentChannelStats | null {
  const v = version == null ? undefined : map.get(version);
  return v && version != null
    ? {
        version,
        runs: v.runs,
        succeeded: v.succeeded,
        failed: v.failed,
        success_rate: v.success_rate,
      }
    : null;
}

/** A promotion that waits: who asked, the answers so far, and what the caller may answer. */
export function PendingRelease({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const refresh = useRefresh(org, agent.slug);
  const { me } = useSession();
  const pending = agent.pending_release;
  const [error, setError] = useState<string | null>(null);
  if (!pending) return null;
  const mine = (me?.email ?? "").toLowerCase();
  const asked = (pending.requested_by ?? "").toLowerCase() === mine;
  const approved = (pending.decisions ?? []).filter(
    (d) => d.decision === "approve",
  );
  const alreadyApproved = approved.some((d) => d.by.toLowerCase() === mine);
  const separation =
    agent.release_policy?.stable?.separation_of_duties !== false;
  const locked = agent.can?.release === false;
  const reason = locked
    ? (agent.cannot_reason ?? t("agents.releases.mayNotDecide"))
    : alreadyApproved
      ? t("agents.releases.alreadyApproved")
      : separation && asked
        ? t("agents.releases.separation")
        : null;
  const decide =
    (decision: "approve" | "reject" | "cancel") =>
    async (text = "") => {
      setError(null);
      try {
        await api.decideAgentRelease(org, agent.slug, pending.id, {
          decision,
          reason: text || null,
        });
        await refresh();
      } catch (cause) {
        const message =
          cause instanceof Error
            ? cause.message
            : t("agents.common.refusedLower");
        setError(message);
        throw cause;
      }
    };
  return (
    <Card
      title={t("agents.releases.waitingApproval")}
      eyebrow={t("agents.channels.productionWord")}
      data-testid="pending-release"
    >
      <div className="space-y-3 text-sm">
        <p>
          <span className="font-mono">v{pending.version}</span>{" "}
          {t("agents.releases.askedBy", {
            who: pending.requested_by ?? t("agents.releases.someone"),
          })}{" "}
          {relative(pending.requested_at)}
          {pending.reason ? ` — “${pending.reason}”` : ""}.{" "}
          {t("agents.releases.stillRuns", {
            version: agent.stable_version ?? "",
          })}
        </p>
        <p data-testid="approvals-count">
          {pending.approvals_required === 1
            ? t("agents.releases.approvalsOne", { count: approved.length })
            : t("agents.releases.approvalsMany", {
                count: approved.length,
                required: pending.approvals_required ?? 0,
              })}
        </p>
        {(pending.decisions ?? []).length > 0 && (
          <ul className="space-y-1 text-xs text-ink-muted">
            {(pending.decisions ?? []).map((d) => (
              <li key={`${d.by}-${d.at}`}>
                {d.by}:{" "}
                {d.decision in DECISION ? t(DECISION[d.decision]!) : d.decision}
                {d.reason ? ` — ${d.reason}` : ""} ({relative(d.at)})
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-start gap-2">
          <Button
            tone="primary"
            size="sm"
            disabled={reason != null}
            aria-describedby="why-no-approve"
            onClick={() => void decide("approve")().catch(() => undefined)}
          >
            {t("agents.releases.approve")}
          </Button>
          <ConfirmedGesture
            question={t("agents.releases.rejectQuestion", {
              version: pending.version ?? "",
            })}
            confirmer={t("agents.releases.reject")}
            reason={{ label: t("agents.releases.why"), required: true }}
            disabled={locked}
            action={decide("reject")}
          >
            {t("agents.releases.reject")}
          </ConfirmedGesture>
          <ConfirmedGesture
            question={t("agents.releases.cancelQuestion")}
            confirmer={t("agents.releases.cancelRequest")}
            tonDuBouton="default"
            disabled={locked && !asked}
            action={decide("cancel")}
          >
            {t("agents.releases.cancelRequest")}
          </ConfirmedGesture>
        </div>
        {reason && (
          <p
            id="why-no-approve"
            className="text-xs text-ink-muted"
            data-testid="approve-reason"
          >
            {reason}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

function num(value: string): number | null {
  const n = Number(value);
  return value.trim() === "" || Number.isNaN(n) ? null : n;
}

/** What saving a revision does, and the gates of production. Folded: most agents never touch it. */
export function ReleasePolicyForm({
  org,
  agent,
}: {
  org: string;
  agent: Agent;
}) {
  const { t } = useMessages();
  const refresh = useRefresh(org, agent.slug);
  const policy = agent.release_policy ?? {};
  const gates = policy.stable ?? {};
  const locked = agent.can?.release === false;
  const [onPublish, setOnPublish] = useState<
    NonNullable<AgentReleasePolicy["on_publish"]>
  >(policy.on_publish ?? "stable");
  const [requireCandidate, setRequireCandidate] = useState(
    gates.require_candidate ?? false,
  );
  const [runs, setRuns] = useState(String(gates.min_candidate_runs ?? 0));
  const [rate, setRate] = useState(
    gates.min_success_rate != null ? String(gates.min_success_rate) : "",
  );
  const [soak, setSoak] = useState(
    gates.min_soak_hours != null ? String(gates.min_soak_hours) : "",
  );
  const [stepUp, setStepUp] = useState(String(gates.step_up_minutes ?? 10));
  const [liveStable, setLiveStable] = useState(
    gates.min_live_score != null ? String(gates.min_live_score) : "",
  );
  const [liveCandidate, setLiveCandidate] = useState(
    policy.candidate?.min_live_score != null
      ? String(policy.candidate.min_live_score)
      : "",
  );
  const [maxEval, setMaxEval] = useState(String(policy.max_eval_usd ?? 2));
  const [approvals, setApprovals] = useState(String(gates.approvals ?? 0));
  const [separation, setSeparation] = useState(
    gates.separation_of_duties ?? true,
  );
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const toStable = onPublish === "stable";
  const summary =
    t(
      (
        {
          stable: "agents.releases.policy.toProduction",
          candidate: "agents.releases.policy.toTesting",
          none: "agents.releases.policy.nothing",
        } as const
      )[policy.on_publish ?? "stable"],
    ) +
    (gates.approvals
      ? gates.approvals === 1
        ? t("agents.releases.policy.approvalOne")
        : t("agents.releases.policy.approvalsMany", { count: gates.approvals })
      : "");

  async function save() {
    setError(null);
    setDone(null);
    try {
      await api.setAgentReleasePolicy(org, agent.slug, {
        on_publish: onPublish,
        candidate: { min_live_score: num(liveCandidate) },
        max_eval_usd: num(maxEval) ?? 2,
        stable: {
          require_candidate: toStable ? false : requireCandidate,
          min_candidate_runs: toStable ? 0 : (num(runs) ?? 0),
          min_success_rate: toStable ? null : num(rate),
          min_soak_hours: toStable ? null : num(soak),
          min_live_score: toStable ? null : num(liveStable),
          step_up_minutes: num(stepUp) ?? 10,
          approvals: num(approvals) ?? 0,
          separation_of_duties: separation,
        },
      });
      setDone(t("agents.releases.policy.saved"));
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }

  const field = (
    label: string,
    value: string,
    set: (v: string) => void,
    extra: {
      min?: number;
      max?: number;
      step?: string;
      hint?: string;
      disabled?: boolean;
    } = {},
  ) => (
    <Field label={label} hint={extra.hint}>
      {(props) => (
        <Input
          {...props}
          type="number"
          min={extra.min}
          max={extra.max}
          step={extra.step}
          value={value}
          onChange={(e) => set(e.target.value)}
          disabled={locked || extra.disabled}
        />
      )}
    </Field>
  );

  return (
    <Disclosure
      title={t("agents.releases.policy.title")}
      summary={summary}
      id="release-policy"
    >
      <form
        className="space-y-3"
        aria-label={t("agents.releases.policy.title")}
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <Field
          label={t("agents.releases.policy.whenSaved")}
          hint={t("agents.releases.policy.whenSavedHint")}
        >
          {(props) => (
            <Select
              {...props}
              value={onPublish}
              onChange={(e) => setOnPublish(e.target.value as typeof onPublish)}
              disabled={locked}
            >
              <option value="stable">
                {t("agents.releases.policy.goesProduction")}
              </option>
              <option value="candidate">
                {t("agents.releases.policy.goesTesting")}
              </option>
              <option value="none">
                {t("agents.releases.policy.movesNothing")}
              </option>
            </Select>
          )}
        </Field>
        <fieldset className="grid gap-3 md:grid-cols-3" disabled={locked}>
          <legend className="mb-1 text-xs font-medium text-ink-muted">
            {t("agents.releases.policy.gates")}
          </legend>
          <label className="flex items-center gap-2 text-sm md:col-span-3">
            <input
              type="checkbox"
              checked={requireCandidate && !toStable}
              onChange={(e) => setRequireCandidate(e.target.checked)}
              disabled={toStable || locked}
            />
            {t("agents.releases.policy.requireCandidate")}
          </label>
          {field(t("agents.releases.policy.runs"), runs, setRuns, {
            min: 0,
            max: 10000,
            disabled: toStable,
          })}
          {field(t("agents.releases.policy.rate"), rate, setRate, {
            min: 0,
            max: 1,
            step: "0.05",
            disabled: toStable,
          })}
          {field(t("agents.releases.policy.soak"), soak, setSoak, {
            min: 0,
            max: 720,
            disabled: toStable,
          })}
          {field(
            t("agents.releases.policy.liveStable"),
            liveStable,
            setLiveStable,
            { min: 0, max: 1, step: "0.05", disabled: toStable },
          )}
          {field(
            t("agents.releases.policy.liveCandidate"),
            liveCandidate,
            setLiveCandidate,
            { min: 0, max: 1, step: "0.05" },
          )}
          {field(t("agents.releases.policy.maxEval"), maxEval, setMaxEval, {
            min: 0.01,
            max: 10,
            step: "any",
          })}
          {field(t("agents.releases.policy.stepUp"), stepUp, setStepUp, {
            min: 1,
            max: 120,
          })}
          {field(
            t("agents.releases.policy.approvals"),
            approvals,
            setApprovals,
            { min: 0, max: 3 },
          )}
          <label className="flex items-center gap-2 text-sm md:col-span-3">
            <input
              type="checkbox"
              checked={separation}
              onChange={(e) => setSeparation(e.target.checked)}
              disabled={locked}
            />
            {t("agents.releases.policy.separation")}
          </label>
        </fieldset>
        {toStable && (
          <p className="text-xs text-ink-muted">
            {t("agents.releases.policy.straight")}
          </p>
        )}
        <p className="text-xs text-ink-muted">
          {t("agents.releases.policy.loosening", {
            minutes: stepUpMinutes(agent),
          })}
        </p>
        <div className="flex gap-2">
          <Button type="submit" tone="primary" size="sm" disabled={locked}>
            {t("agents.releases.policy.save")}
          </Button>
        </div>
        {done && (
          <p role="status" className="text-sm">
            {done}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Disclosure>
  );
}

const STATUS_TONE: Record<AgentRelease["status"], Tone> = {
  done: "ok",
  pending_approval: "warn",
  rejected: "danger",
  cancelled: "neutral",
  superseded: "neutral",
};

const KIND_LABEL: Record<AgentRelease["kind"], MessageKey> = {
  publish: "agents.releases.kind.publish",
  promote: "agents.releases.kind.promote",
  rollback: "agents.releases.kind.rollback",
  withdraw: "agents.releases.kind.withdraw",
  baseline: "agents.releases.kind.baseline",
};

const RELEASE_STATUS: Record<string, MessageKey> = {
  done: "agents.releases.status.done",
  pending_approval: "agents.releases.status.pending",
  rejected: "agents.releases.status.rejected",
  cancelled: "agents.releases.status.cancelled",
  superseded: "agents.releases.status.superseded",
};

const DECISION: Record<string, MessageKey> = {
  approve: "agents.releases.decision.approve",
  reject: "agents.releases.decision.reject",
  cancel: "agents.releases.decision.cancel",
};

/** Every move of the channels, newest first: when, what, from what to what, who, why, and how it ended. */
export function ReleaseHistory({ history }: { history: AgentRelease[] }) {
  const { t } = useMessages();
  if (history.length === 0)
    return (
      <Empty title={t("agents.releases.noRelease")}>
        {t("agents.releases.noReleaseBody")}
      </Empty>
    );
  return (
    <Card
      title={t("agents.releases.historyTitle")}
      padding="none"
      className="overflow-hidden"
    >
      <Table
        aria-label={t("agents.releases.historyTitle")}
        data-testid="release-history"
      >
        <THead>
          <TR>
            <TH>{t("agents.releases.col.when")}</TH>
            <TH>{t("agents.releases.col.what")}</TH>
            <TH>{t("agents.releases.col.channel")}</TH>
            <TH>{t("agents.releases.col.revision")}</TH>
            <TH>{t("agents.releases.col.by")}</TH>
            <TH>{t("agents.releases.reason")}</TH>
            <TH>{t("agents.page.status")}</TH>
          </TR>
        </THead>
        <TBody>
          {history.map((r) => (
            <TR key={r.id}>
              <TD className="font-mono text-xs">{shortDate(r.requested_at)}</TD>
              <TD>{t(KIND_LABEL[r.kind])}</TD>
              <TD>
                {r.channel === "stable"
                  ? t("agents.channels.productionWord")
                  : t("agents.channels.testingWord")}
              </TD>
              <TD className="font-mono">
                {r.kind === "withdraw"
                  ? t("agents.releases.out", {
                      version: r.previous_version ?? "?",
                    })
                  : `${r.previous_version != null && r.kind !== "baseline" ? `v${r.previous_version} → ` : ""}v${r.version}${r.channel === "candidate" && r.percent ? ` · ${r.percent} %` : ""}`}
              </TD>
              <TD className="text-xs text-ink-muted">
                {r.requested_by ?? "—"}
              </TD>
              <TD className="text-xs text-ink-muted">{r.reason ?? ""}</TD>
              <TD>
                <Badge tone={STATUS_TONE[r.status]}>
                  {r.status in RELEASE_STATUS
                    ? t(RELEASE_STATUS[r.status]!)
                    : r.status.replace("_", " ")}
                </Badge>
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </Card>
  );
}

/** The Lifecycle tab: the pipeline, a waiting approval, the history, the policy, and `children` (the agent's own status). */
export function LifecycleTab({
  org,
  agent,
  children,
}: {
  org: string;
  agent: Agent;
  children?: ReactNode;
}) {
  const { t } = useMessages();
  const releases = useInfiniteQuery({
    queryKey: ["agent-releases", org, agent.slug],
    queryFn: ({ pageParam }) =>
      api.agentReleases(org, agent.slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const loaded = releases.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <ChannelBadges agent={agent} />
        <span className="text-xs text-ink-muted">
          {t("agents.releases.lead")}
        </span>
      </div>
      {agent.can?.release === false && (
        <Alert tone="warn" title={t("agents.releases.readOnly")}>
          {agent.cannot_reason ?? t("agents.releases.mayNotRelease")}
        </Alert>
      )}
      {releases.error ? (
        <ErrorNote>{String(releases.error)}</ErrorNote>
      ) : (
        <ReleasePipeline org={org} agent={agent} history={loaded} />
      )}
      <PendingRelease org={org} agent={agent} />
      <ReleaseHistory history={loaded} />
      {releases.hasNextPage && (
        <Button
          size="sm"
          onClick={() => void releases.fetchNextPage()}
          disabled={releases.isFetchingNextPage}
        >
          {t("agents.common.more")}
        </Button>
      )}
      <ReleasePolicyForm
        key={JSON.stringify(agent.release_policy)}
        org={org}
        agent={agent}
      />
      {children}
    </div>
  );
}

/** For the versions table and the history S40-12 builds: where a revision sits (re-exported). */
export { RevisionChannels };

/** A link from the overview: the lifecycle tab is where releases are managed. */
export function ManageReleases({ slug }: { slug: string }) {
  const { t } = useMessages();
  return (
    <Link href={`/agents/${slug}?tab=lifecycle`} className="text-sm underline">
      {t("agents.releases.manage")}
    </Link>
  );
}
