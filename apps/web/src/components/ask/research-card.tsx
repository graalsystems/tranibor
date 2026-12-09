// SPDX-License-Identifier: Apache-2.0
/**
 * Research in a discussion (S63-78, ADR 0239): the card of a job that runs, the suggestion to start one and the
 * summary a finished one leaves in the thread. The Research switch and the Start of a suggestion are the
 * person's own gestures; Stop is the work item's own stop. Closing the page loses nothing: the job runs on the
 * server and its report is posted back into the discussion.
 */
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { MarkdownView, safeHref } from "@/components/markdown-view";
import { Button, Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { assistantsApi, type ConversationAction, type ConversationJob, type ConversationReport } from "@/lib/assistants-api";
import { askErrorCodeOf, askErrorKey } from "@/lib/ask-errors";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { elapsedLabel, reportLinkOf } from "@/lib/research";
import { SourceList } from "./source-list";

/** How often a running job is looked at again. */
export const JOBS_POLL_MS = 5000;

export const jobsKey = (id: string) => ["conversation-jobs", id] as const;

/**
 * Why a research could not be started or stopped, in the catalogue's words (S63-113): the message of the
 * refusal's code when the table knows it, else `fallback`. Never the server's own text, which is English.
 */
function sayFailure(t: (key: MessageKey) => string, cause: unknown, fallback: MessageKey): string {
  const key = askErrorKey(askErrorCodeOf(cause));
  return key === "ask.error.unknown" ? t(fallback) : t(key);
}

const live = (job: ConversationJob) => job.status !== "ended";

/** The discussion's jobs, read every 5 s while one of them runs. A job that ends brings its report into the thread. */
export function useJobs(id: string) {
  const client = useQueryClient();
  const jobs = useQuery({
    queryKey: jobsKey(id),
    queryFn: () => assistantsApi.conversationJobs(id),
    refetchInterval: (query) => ((query.state.data?.items ?? []).some(live) ? JOBS_POLL_MS : false),
  });
  const running = new Set((jobs.data?.items ?? []).filter(live).map((j) => j.id));
  const before = useRef<Set<string>>(new Set());
  useEffect(() => {
    const ended = [...before.current].some((job) => !running.has(job));
    before.current = running;
    if (ended) void client.invalidateQueries({ queryKey: ["conversation", id] });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobs.data]);
  return jobs;
}

function Elapsed({ seconds }: { seconds: number }) {
  const { t } = useMessages();
  const e = elapsedLabel(seconds);
  if (e.unit === "s") return <>{t("ask.research.elapsedS", { n: e.value })}</>;
  if (e.unit === "min") return <>{t("ask.research.elapsedMin", { n: e.value })}</>;
  return <>{t("ask.research.elapsedH", { n: e.value, m: e.rest ?? 0 })}</>;
}

/** One job that runs: the step it is at, what it has read, how long it has run, and Stop. */
export function ResearchCard({ job, conversation }: { job: ConversationJob; conversation: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  async function stop() {
    setError(null);
    setStopping(true);
    try {
      await api.stopWorkItem(job.id, t("ask.research.stopReason"));
      await Promise.all([
        client.invalidateQueries({ queryKey: jobsKey(conversation) }),
        client.invalidateQueries({ queryKey: ["conversation", conversation] }),
      ]);
    } catch (cause) {
      setError(sayFailure(t, cause, "ask.research.stopFailed"));
    } finally {
      setStopping(false);
    }
  }
  return (
    <Card padding="sm" title={t("ask.research.title")} eyebrow={job.key} data-testid="research-card">
      <p className="text-sm" aria-live="polite">
        {job.status === "paused" ? `${t("ask.research.paused")} · ` : ""}
        {job.step}
      </p>
      <p className="mt-1 text-xs text-ink-muted">
        {t("ask.research.progress", { searches: job.counts.searches, pages: job.counts.sources_read })} · <Elapsed seconds={job.elapsed_seconds} />
      </p>
      <p className="mt-1 text-xs text-ink-muted">{t("ask.research.closeNote")}</p>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="mt-2">
        <Button size="sm" disabled={stopping} onClick={() => void stop()}>
          {t("ask.research.stop")}
        </Button>
      </div>
    </Card>
  );
}

/** The jobs that run, one card each. */
export function ResearchCards({ id }: { id: string }) {
  const jobs = useJobs(id);
  return (
    <>
      {(jobs.data?.items ?? []).filter(live).map((job) => (
        <ResearchCard key={job.id} job={job} conversation={id} />
      ))}
    </>
  );
}

/**
 * The assistant proposes research: what it costs in time, and one click. Start confirms the proposal (the
 * person's own click, in their session); Not now refuses it. Nothing starts before the click.
 */
export function SuggestedResearch({
  action,
  conversation,
  onDecided,
}: {
  action: ConversationAction;
  conversation: string;
  onDecided: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const asked = (action.arguments as { inputs?: { question?: string } } | undefined)?.inputs?.question;
  async function decide(start: boolean) {
    setError(null);
    setBusy(true);
    try {
      if (start) await assistantsApi.confirmAction(conversation, action.id);
      else await assistantsApi.refuseAction(conversation, action.id, t("ask.research.suggestLaterReason"));
      await client.invalidateQueries({ queryKey: jobsKey(conversation) });
      onDecided();
    } catch (cause) {
      setError(sayFailure(t, cause, "ask.research.startFailed"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card padding="sm" title={t("ask.research.suggestTitle")} data-testid="research-suggestion">
      {asked && <p className="text-sm italic">{asked}</p>}
      <p className="mt-1 text-sm">{t("ask.research.suggestBody")}</p>
      <p className="mt-1 text-xs text-ink-muted">{t("proposal.safe")}</p>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" tone="primary" disabled={busy} onClick={() => void decide(true)}>
          {t("ask.research.suggestStart")}
        </Button>
        <Button size="sm" disabled={busy} onClick={() => void decide(false)}>
          {t("ask.research.suggestLater")}
        </Button>
      </div>
    </Card>
  );
}

/**
 * What a finished research leaves in the thread: the six lines of its summary with numbered sources, the full
 * report, and Save to ticket (which asks the assistant for a proposal: the person still confirms it). The text
 * is the agent's, from what it read: shown as data, linked only to safe addresses.
 */
export function ReportSummary({
  report: view,
  onSave,
  index,
}: {
  report: ConversationReport;
  onSave?: (workItem: string) => void;
  index: number;
}) {
  const { t } = useMessages();
  const prefix = `r${index}-`;
  const report = reportLinkOf(view.link);
  const href = report ? safeHref(report.href) : null;
  return (
    <Card padding="sm" title={t("ask.research.reportTitle")} data-testid="report-summary">
      <MarkdownView text={view.summary} sources={view.sources ?? []} idPrefix={prefix} sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
      <div className="mt-2">
        <SourceList sources={view.sources ?? []} idPrefix={prefix} />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {href && (
          <a href={href} target="_blank" rel="noopener noreferrer" className="text-sm underline">
            {t("ask.research.open")}
          </a>
        )}
        {onSave && report && (
          <Button size="sm" onClick={() => onSave(report.id)}>
            {t("ask.research.save")}
          </Button>
        )}
      </div>
    </Card>
  );
}
