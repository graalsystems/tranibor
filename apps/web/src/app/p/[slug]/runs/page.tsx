// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { ImportedBadge } from "@/components/imported-badge";
import { QueuedReason } from "@/components/queued-reason";
import {
  Card,
  ReadState,
  Select,
  RunBadge,
  buttonClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { duration, relative, shortDate, usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import type { ProjectRun } from "@/lib/types";
import { runStatusWord } from "@/lib/statuses";

/** The statuses the API narrows the list to (`RunSummary.status`). */
const STATUSES: { value: string; label: MessageKey }[] = [
  { value: "", label: "project.runs.all" },
  { value: "queued", label: "project.runs.queued" },
  { value: "running", label: "project.runs.running" },
  { value: "succeeded", label: "project.runs.succeeded" },
  { value: "failed", label: "project.runs.failed" },
  { value: "cancelled", label: "project.runs.cancelled" },
  { value: "timed_out", label: "project.runs.timedOut" },
];

/** A run still in flight: the only ones a person may stop (ADR 0142 §2). */
function inFlight(run: ProjectRun): boolean {
  return run.status === "queued" || run.status === "running";
}

/** How long it ran: from its start to its end, or to now while it runs. */
function seconds(run: ProjectRun): number | null {
  if (!run.started_at) return null;
  const end = run.ended_at ? new Date(run.ended_at) : new Date();
  return (end.getTime() - new Date(run.started_at).getTime()) / 1000;
}

/**
 * A project's runs (rule A, ADR 0265): every step an agent or a tool ran, newest first, with the work
 * item it ran for, its step, agent, status, start, duration, cost and model; searchable, sortable, in
 * pages, narrowed by status by the API; a row opens the run. The API pages the runs (ADR 0206) and a
 * project's history only grows: the list reads 200 at a time and Next on the last page reads the next
 * ones. Ticked runs in flight are stopped with a reason, confirmed first, each refusal named.
 */
export default function ProjectRunsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const client = useQueryClient();
  const [status, setStatus] = useState("");
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const runs = useInfiniteQuery({
    queryKey: ["project-runs", slug, status],
    queryFn: ({ pageParam }) =>
      api.projectRuns(slug, {
        cursor: pageParam,
        limit: 200,
        status: status || undefined,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = runs.data?.pages.flatMap((page) => page.items) ?? [];
  const base = `/p/${encodeURIComponent(slug)}`;

  const bulkActions: BulkAction<ProjectRun>[] = [
    {
      key: "stop",
      label: t("project.runs.stop"),
      tone: "danger",
      disabled: (chosen) => chosen.some((run) => !inFlight(run)),
      confirm: (chosen) =>
        t("project.runs.stopQuestion", {
          n: chosen.length,
          runs: chosen
            .map((run) => `${run.work_item_key} · ${run.stage_role}`)
            .join(", "),
        }),
      reason: { label: t("project.runs.why"), required: true },
      run: async (chosen, reason) => {
        setOutcome(null);
        setOutcome(
          await onEach(
            chosen,
            (run) => `${run.work_item_key} · ${run.stage_role}`,
            (run) => api.cancelRun(run.id, reason ?? ""),
          ),
        );
        await client.invalidateQueries({ queryKey: ["project-runs", slug] });
      },
    },
  ];

  const dash = <span className="text-ink-muted">—</span>;
  const columns: DataColumn<ProjectRun>[] = [
    {
      key: "run",
      header: t("project.runs.run"),
      cell: (run) => (
        <span className="font-mono text-xs" title={run.id} data-verbatim>
          {run.id.slice(0, 8)}
        </span>
      ),
      sortValue: (run) => run.id,
    },
    {
      key: "item",
      header: t("project.runs.workItem"),
      cell: (run) => (
        <span className="flex flex-col">
          <Link
            href={`${base}/items/${encodeURIComponent(run.work_item_id ?? run.work_item_key)}`}
            className="font-mono text-xs"
            data-verbatim
          >
            {run.work_item_key}
          </Link>
          <span className="text-xs text-ink-muted">{run.work_item_title}</span>
        </span>
      ),
      sortValue: (run) => run.work_item_key,
    },
    {
      key: "step",
      header: t("project.runs.step"),
      cell: (run) => (
        <span>
          {run.stage_role}
          {(run.attempt ?? 1) > 1 && (
            <span className="ml-1 text-xs text-ink-muted">
              {t("project.runs.attempt", { n: run.attempt ?? 1 })}
            </span>
          )}
          <ImportedBadge imported={run.imported} className="ml-2" />
        </span>
      ),
      sortValue: (run) => run.stage_role,
    },
    {
      key: "agent",
      header: t("project.runs.agent"),
      cell: (run) =>
        run.agent_slug ? (
          <span data-verbatim>
            {run.agent_slug}
            {run.agent_version ? ` v${run.agent_version}` : ""}
          </span>
        ) : (
          dash
        ),
      sortValue: (run) => run.agent_slug,
      className: "text-xs",
    },
    {
      key: "status",
      header: t("project.runs.status"),
      cell: (run) => (
        <span className="flex flex-col items-start gap-1">
          <RunBadge status={run.status} />
          <QueuedReason status={run.status} reason={run.queued_reason} />
        </span>
      ),
      sortValue: (run) => run.status,
    },
    {
      key: "started",
      header: t("project.runs.started"),
      cell: (run) =>
        run.started_at ? (
          <span
            className="text-xs whitespace-nowrap"
            title={shortDate(run.started_at)}
          >
            {relative(run.started_at)}
          </span>
        ) : (
          dash
        ),
      sortValue: (run) => run.started_at,
    },
    {
      key: "duration",
      header: t("project.runs.duration"),
      cell: (run) => duration(seconds(run)),
      sortValue: (run) => seconds(run),
      align: "right",
    },
    {
      key: "cost",
      header: t("project.runs.cost"),
      cell: (run) => usd(run.cost_usd ?? 0),
      sortValue: (run) => run.cost_usd ?? 0,
      align: "right",
    },
    {
      key: "model",
      header: t("project.runs.model"),
      cell: (run) =>
        run.model ? (
          <code className="text-xs" data-verbatim>
            {run.model}
          </code>
        ) : (
          dash
        ),
      sortValue: (run) => run.model,
    },
  ];

  return (
    <Card title={t("project.runs.heading")}>
      {!runs.data ? (
        <ReadState lecture={runs} quoi={t("project.runs.read")} />
      ) : (
        <div className="space-y-3" data-testid="project-runs">
          {outcome && (
            <BulkOutcomeNote outcome={outcome} testId="project-runs-outcome" />
          )}
          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(run) => run.id}
            searchText={(run) =>
              [
                run.id,
                run.work_item_key,
                run.work_item_title,
                run.stage_role,
                run.agent_slug ?? "",
                run.status,
                runStatusWord(run.status, t),
                run.model ?? "",
              ].join(" ")
            }
            searchPlaceholder={t("project.runs.search")}
            rowHref={(run) => `${base}/runs/${encodeURIComponent(run.id)}`}
            bulkActions={bulkActions}
            caption={t("project.runs.heading")}
            empty={t("project.runs.none")}
            more={{
              hasMore: Boolean(runs.hasNextPage),
              loading: runs.isFetchingNextPage,
              load: () => runs.fetchNextPage(),
            }}
            toolbar={
              <>
                <label className="flex items-center gap-2">
                  <span className="text-xs text-ink-muted">
                    {t("project.runs.filter")}
                  </span>
                  <Select
                    value={status}
                    onChange={(event) => setStatus(event.target.value)}
                    className="w-auto"
                  >
                    {STATUSES.map((s) => (
                      <option key={s.value} value={s.value}>
                        {t(s.label)}
                      </option>
                    ))}
                  </Select>
                </label>
                <Link
                  href={`${base}/items`}
                  className={buttonClasses("secondary", "md")}
                >
                  {t("project.items.heading")}
                </Link>
              </>
            }
          />
        </div>
      )}
    </Card>
  );
}
