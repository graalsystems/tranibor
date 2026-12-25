// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import Link from "next/link";
import { Button, CostChip, Empty, ReadState, Select, StateBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import type { WorkItemDto as WorkItem } from "@/lib/types";

export type RunsFilter = "all" | "open" | "ended";

/** A space's work item keeps its address under the space's slug: the API serves that page for a space (ADR 0348 §5). */
export function runPath(item: Pick<WorkItem, "id" | "project_slug">): string {
  return `/p/${encodeURIComponent(item.project_slug)}/items/${encodeURIComponent(item.id)}`;
}

/**
 * The runs of the person's space, newest first (`listMySpaceRuns`): what their tasks, recipes, event rules, research
 * and launches from a discussion started, open or ended. `limit` shows the first ones only (the overview).
 */
export function SpaceRuns({ org, limit, filter = "all" }: { org: string; limit?: number; filter?: RunsFilter }) {
  const { t } = useMessages();
  const open = filter === "all" ? undefined : filter === "open";
  const list = useInfiniteQuery({
    queryKey: ["my-space-runs", org, filter, limit ?? "all"],
    queryFn: ({ pageParam }) => api.mySpaceRuns(org, { open, cursor: pageParam, limit: limit ?? 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!org,
  });
  const rows = (list.data?.pages ?? []).flatMap((page) => page.items ?? []);
  if (!list.data) return <ReadState lecture={list} quoi={t("shell.space.runsReading")} />;
  if (rows.length === 0)
    return (
      <Empty icon={Activity} hue={1}>
        {t("shell.space.runsNone")}
      </Empty>
    );
  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table data-testid="space-runs">
          <thead>
            <tr>
              <th>{t("shell.space.runTitle")}</th>
              <th>{t("shell.space.runState")}</th>
              <th>{t("shell.space.runStarted")}</th>
              <th className="text-right">{t("shell.space.runCost")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit ?? rows.length).map((item) => (
              <tr key={item.id} className="hover:bg-surface-muted">
                <td>
                  <Link href={runPath(item)} className="no-underline hover:underline" data-verbatim>
                    {item.title}
                  </Link>
                </td>
                <td>
                  <StateBadge state={item.state} display={item.state_display} outcome={item.state_outcome} />
                </td>
                <td className="whitespace-nowrap text-ink-muted">{item.created_at ? relative(item.created_at) : "—"}</td>
                <td className="text-right">
                  <CostChip costUsd={item.totals?.cost_usd} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {limit === undefined && list.hasNextPage && (
        <Button size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
          {t("shell.space.more")}
        </Button>
      )}
    </div>
  );
}

/** The runs tab's filter: all, the open ones, the ended ones. */
export function RunsFilterSelect({ value, onChange }: { value: RunsFilter; onChange: (next: RunsFilter) => void }) {
  const { t } = useMessages();
  return (
    <label className="space-y-1 text-xs text-ink-muted">
      <span>{t("shell.space.runsShow")}</span>
      <Select
        aria-label={t("shell.space.runsShow")}
        className="w-auto"
        value={value}
        onChange={(event) => onChange(event.target.value as RunsFilter)}
      >
        <option value="all">{t("shell.space.runsAll")}</option>
        <option value="open">{t("shell.space.runsOpen")}</option>
        <option value="ended">{t("shell.space.runsEnded")}</option>
      </Select>
    </label>
  );
}
