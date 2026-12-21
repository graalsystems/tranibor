// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { ProjectMemorySummary } from "@/lib/types";

/**
 * What the agents of each project learnt (#2776). What runs write lands in the project's own memory, not
 * in an organisation memory: this card lists the projects the caller reads, with their review queue, how
 * many recent runs received a memory, and whether their memory answers at all.
 */
export function ProjectMemoriesCard({ org }: { org: string }) {
  const { t } = useMessages();
  const overview = useQuery({
    queryKey: ["memory-overview", org],
    queryFn: () => api.projectMemoryOverview(org),
  });
  const rows = overview.data?.projects ?? [];
  const failing = rows.filter((row) => row.health === "failing");
  return (
    <Card title={t("shell.memories.projectMemories")}>
      {overview.isError ? (
        <ErrorNote>{String(overview.error)}</ErrorNote>
      ) : !overview.data ? (
        <p className="text-sm text-ink-muted">{t("shell.memories.reading")}</p>
      ) : rows.length === 0 ? (
        <Empty title={t("shell.memories.noProject")}>
          {t("shell.memories.noProjectHint")}
        </Empty>
      ) : (
        <div className="space-y-3">
          {failing.length > 0 && (
            <ErrorNote>
              {t("shell.memories.failing", {
                projects: failing.map((row) => row.project).join(", "),
              })}
            </ErrorNote>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="project-memories">
              <thead className="text-left text-xs text-ink-muted">
                <tr>
                  <th className="py-1 font-normal">
                    {t("shell.memories.project")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.health")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.pending")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.fedRuns", {
                      weeks: overview.data.weeks ?? 4,
                    })}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.lastFed")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.project} className="border-t border-line">
                    <td className="py-2">
                      <Link
                        href={`/p/${row.project}/memory`}
                        className="font-medium hover:underline"
                      >
                        {row.name ?? row.project}
                      </Link>
                    </td>
                    <td className="text-xs">
                      <MemoryHealthLabel summary={row} />
                    </td>
                    <td className="text-xs">{pendingLabel(row)}</td>
                    <td className="text-xs">
                      {row.runs_fed ?? 0} / {row.runs ?? 0}
                    </td>
                    <td className="text-xs">
                      {row.last_fed_at ? shortDate(row.last_fed_at) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Card>
  );
}

function pendingLabel(row: ProjectMemorySummary): string {
  if (row.pending === null || row.pending === undefined) return "—";
  return row.pending_more ? `${row.pending}+` : String(row.pending);
}

export function MemoryHealthLabel({
  summary,
}: {
  summary: ProjectMemorySummary;
}) {
  const { t } = useMessages();
  if (summary.health === "failing") {
    return (
      <span className="text-danger-text" title={summary.health_detail ?? ""}>
        {t("shell.memories.healthFailing")}
      </span>
    );
  }
  if (summary.ingestion_failing) {
    return (
      <span className="text-danger-text" title={summary.ingestion_error ?? ""}>
        {t("shell.memories.learningStopped")}
      </span>
    );
  }
  if (summary.health === "ok")
    return <span>{t("shell.memories.healthOk")}</span>;
  return (
    <span className="text-ink-muted">{t("shell.memories.healthOff")}</span>
  );
}

/**
 * On a project's memory page: says so when its memory does not answer, or when no recent run received
 * one (#2776). Silent when all is well.
 */
export function ProjectMemoryHealthNote({ project }: { project: string }) {
  const { t } = useMessages();
  const health = useQuery({
    queryKey: ["memory-health", project],
    queryFn: () => api.projectMemoryHealth(project),
  });
  const summary = health.data;
  if (!summary) return null;
  if (summary.health === "failing") {
    return (
      <ErrorNote>
        {summary.health_detail
          ? t("project.memory.failing", { detail: summary.health_detail })
          : t("project.memory.failingReader")}
      </ErrorNote>
    );
  }
  if (summary.health === "ok" && (summary.runs ?? 0) > 0 && !summary.runs_fed) {
    return (
      <p className="text-sm text-ink-muted" data-testid="memory-unfed">
        {t("project.memory.unfed", {
          runs: summary.runs ?? 0,
          weeks: 4,
        })}
      </p>
    );
  }
  return null;
}

/**
 * In the inbox: the projects whose memory stopped learning, their last ingestion having failed (#2776), or
 * whose runs could not read it, their last read having failed (#3544).
 * Nothing to decide, but someone must know: on dev the embedding provider ran out of credit and a week of
 * lessons was lost without a word. Silent when no memory fails.
 */
export function MemoryFailuresCard({
  failures,
}: {
  failures: ProjectMemorySummary[];
}) {
  const { t } = useMessages();
  if (failures.length === 0) return null;
  return (
    <Card title={t("shell.memories.learningStopped")}>
      <p className="mb-3 max-w-3xl text-sm text-ink-muted">
        {t("shell.memories.learningStoppedHint")}
      </p>
      <ul className="space-y-2" data-testid="memory-failures">
        {failures.map((row) => (
          <li
            key={row.project}
            className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
          >
            <Link
              href={`/p/${row.project}/memory`}
              className="font-medium hover:underline"
            >
              {row.name ?? row.project}
            </Link>
            <span className="text-xs text-ink-muted">
              {row.ingestion_failing
                ? t("shell.memories.learningStoppedSince", {
                    when: row.ingestion_failed_at
                      ? relative(row.ingestion_failed_at)
                      : "—",
                    last: row.last_ingested_at
                      ? relative(row.last_ingested_at)
                      : t("shell.memories.never"),
                  })
                : t("shell.memories.readsFailing")}
            </span>
            {row.health_detail || row.ingestion_error ? (
              <span className="w-full text-xs text-danger-text" data-verbatim>
                {row.health_detail || row.ingestion_error}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}
