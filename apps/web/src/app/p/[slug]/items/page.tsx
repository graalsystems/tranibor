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
import { WorkflowChip } from "@/components/workflow-chip";
import { Badge, Card, ReadState, Select, buttonClasses } from "@/components/ui";
import { api, WORK_ITEMS_CAP } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { duration, relative, shortDate, usd } from "@/lib/format";
import { holderName, type Holder } from "@/lib/holder";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import type { WorkItemDto } from "@/lib/types";

const HOLDERS = {
  all: "workflow.responsible.board.all",
  mine: "workflow.responsible.board.mine",
  unheld: "workflow.responsible.board.unheld",
} as const;

/** A work item that ended (its state is terminal, or it was closed) takes no more control gesture. */
function ended(item: WorkItemDto): boolean {
  return Boolean(item.state_outcome || item.closed_at);
}

/**
 * A project's work items as a list (rule A, ADR 0265), beside the board that shows them by state: key,
 * title, workflow, state, holder, runs, duration, cost, created and closed; searchable, sortable, in
 * pages, narrowed to the caller's or the unheld ones by the API. The API pages the work items (ADR
 * 0206): the list reads up to 1000 at a time, as the board does, and Next on the last page reads the
 * next thousand. Ticked work items are paused, resumed or stopped (with a reason, confirmed first),
 * each refusal named. Create opens `/p/<slug>/items/new`.
 */
export default function ProjectItemsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const client = useQueryClient();
  const [holder, setHolder] = useState<Holder>("all");
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  // Under `["items", slug]`: what refreshes the board (a gesture, the live feed) refreshes the list.
  const items = useInfiniteQuery({
    queryKey: ["items", slug, "list", holder],
    queryFn: ({ pageParam }) =>
      api.allWorkItems(slug, WORK_ITEMS_CAP, {
        ...(holder === "all"
          ? {}
          : { responsible: holder === "mine" ? "me" : "none" }),
        ...(pageParam ? { cursor: pageParam } : {}),
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = items.data?.pages.flatMap((page) => page.items) ?? [];
  const base = `/p/${encodeURIComponent(slug)}`;

  async function settle(
    chosen: WorkItemDto[],
    gesture: (item: WorkItemDto) => Promise<unknown>,
  ) {
    setOutcome(null);
    setOutcome(await onEach(chosen, (item) => item.tracker_key, gesture));
    await client.invalidateQueries({ queryKey: ["items", slug] });
  }
  const keys = (chosen: WorkItemDto[]) =>
    chosen.map((item) => item.tracker_key).join(", ");

  const bulkActions: BulkAction<WorkItemDto>[] = [
    {
      key: "pause",
      label: t("project.items.pause"),
      disabled: (chosen) => chosen.some((item) => ended(item) || item.paused),
      run: (chosen) => settle(chosen, (item) => api.action(item.id, "pause")),
    },
    {
      key: "resume",
      label: t("project.items.resume"),
      disabled: (chosen) => chosen.some((item) => !item.paused),
      run: (chosen) => settle(chosen, (item) => api.action(item.id, "resume")),
    },
    {
      key: "stop",
      label: t("project.items.stop"),
      tone: "danger",
      // Stopping cancels the run in flight and ends the work item: it is confirmed, with a reason (ADR 0142 §3).
      disabled: (chosen) => chosen.some(ended),
      confirm: (chosen) =>
        t("project.items.stopQuestion", {
          n: chosen.length,
          keys: keys(chosen),
        }),
      reason: { label: t("project.items.why"), required: true },
      run: (chosen, reason) =>
        settle(chosen, (item) => api.stopWorkItem(item.id, reason ?? "")),
    },
  ];

  const dash = <span className="text-ink-muted">—</span>;
  const columns: DataColumn<WorkItemDto>[] = [
    {
      key: "key",
      header: t("project.items.key"),
      cell: (item) => (
        <span className="font-mono text-xs" data-verbatim>
          {item.tracker_key}
        </span>
      ),
      sortValue: (item) => item.tracker_key,
    },
    {
      key: "title",
      header: t("project.items.title"),
      cell: (item) => (
        <span>
          {item.title}
          <ImportedBadge imported={item.imported} className="ml-2" />
        </span>
      ),
      sortValue: (item) => item.title,
    },
    {
      key: "workflow",
      header: t("project.items.workflow"),
      cell: (item) =>
        item.workflow_name ? (
          <WorkflowChip
            name={item.workflow_name}
            version={item.workflow_version}
          />
        ) : (
          dash
        ),
      sortValue: (item) => item.workflow_name,
    },
    {
      key: "state",
      header: t("project.items.state"),
      cell: (item) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          {item.state_display ?? item.state}
          {item.paused && (
            <Badge tone="warn" variant="soft">
              {t("project.items.paused")}
            </Badge>
          )}
        </span>
      ),
      sortValue: (item) => item.state_display ?? item.state,
    },
    {
      key: "holder",
      header: t("project.items.holder"),
      cell: (item) =>
        item.responsible ? (
          <span data-verbatim>{holderName(item.responsible)}</span>
        ) : (
          dash
        ),
      sortValue: (item) =>
        item.responsible ? holderName(item.responsible) : null,
      className: "text-xs",
    },
    {
      key: "runs",
      header: t("project.items.runs"),
      cell: (item) => item.totals?.runs ?? 0,
      sortValue: (item) => item.totals?.runs ?? 0,
      align: "right",
    },
    {
      key: "duration",
      header: t("project.items.duration"),
      cell: (item) => duration(item.totals?.duration_s),
      sortValue: (item) => item.totals?.duration_s ?? 0,
      align: "right",
    },
    {
      key: "cost",
      header: t("project.items.cost"),
      cell: (item) => usd(item.totals?.cost_usd ?? 0),
      sortValue: (item) => item.totals?.cost_usd ?? 0,
      align: "right",
    },
    {
      key: "created",
      header: t("project.items.created"),
      cell: (item) => (
        <span
          className="text-xs whitespace-nowrap"
          title={shortDate(item.created_at)}
        >
          {relative(item.created_at)}
        </span>
      ),
      sortValue: (item) => item.created_at,
    },
    {
      key: "closed",
      header: t("project.items.closed"),
      cell: (item) =>
        item.closed_at ? (
          <span
            className="text-xs whitespace-nowrap"
            title={shortDate(item.closed_at)}
          >
            {relative(item.closed_at)}
          </span>
        ) : (
          dash
        ),
      sortValue: (item) => item.closed_at,
    },
  ];

  return (
    <Card title={t("project.items.heading")}>
      {!items.data ? (
        <ReadState lecture={items} quoi={t("project.items.read")} />
      ) : (
        <div className="space-y-3" data-testid="work-items">
          {outcome && (
            <BulkOutcomeNote outcome={outcome} testId="work-items-outcome" />
          )}
          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(item) => item.id}
            searchText={(item) =>
              [
                item.tracker_key,
                item.title,
                item.workflow_name ?? "",
                item.state,
                item.state_display ?? "",
                item.responsible ? holderName(item.responsible) : "",
                item.reporter ?? "",
              ].join(" ")
            }
            searchPlaceholder={t("project.items.search")}
            rowHref={(item) => `${base}/items/${encodeURIComponent(item.id)}`}
            bulkActions={bulkActions}
            createHref={`${base}/items/new`}
            createLabel={t("board.newWorkItem")}
            caption={t("project.items.heading")}
            initialSort={{ key: "created", direction: "desc" }}
            empty={t("project.items.none")}
            more={{
              hasMore: Boolean(items.hasNextPage),
              loading: items.isFetchingNextPage,
              load: () => items.fetchNextPage(),
            }}
            toolbar={
              <>
                <label className="flex items-center gap-2">
                  <span className="text-xs text-ink-muted">
                    {t("workflow.responsible.board.filter")}
                  </span>
                  <Select
                    value={holder}
                    onChange={(event) =>
                      setHolder(event.target.value as Holder)
                    }
                    className="w-auto"
                  >
                    {(Object.keys(HOLDERS) as Holder[]).map((h) => (
                      <option key={h} value={h}>
                        {t(HOLDERS[h])}
                      </option>
                    ))}
                  </Select>
                </label>
                <Link
                  href={`${base}/board`}
                  className={buttonClasses("secondary", "md")}
                >
                  {t("project.items.board")}
                </Link>
                <Link
                  href={`${base}/runs`}
                  className={buttonClasses("secondary", "md")}
                >
                  {t("project.runs.heading")}
                </Link>
              </>
            }
          />
        </div>
      )}
    </Card>
  );
}
