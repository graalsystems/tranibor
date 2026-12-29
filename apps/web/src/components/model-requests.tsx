// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Badge, ErrorNote, ReadState, Select, Tabs, tabClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useDataPolicyMode } from "@/lib/data-policy";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { ModelRequest, ModelRequestStatus } from "@tranibor/contracts/api";

/** The two pages of the organisation's models: the catalogue, and what members ask of it. */
export function ModelTabs({ active }: { active: "models" | "requests" }) {
  const { t } = useMessages();
  return (
    <Tabs aria-label={t("partsB.adminModelRequests.tabs")}>
      {(
        [
          ["models", "/admin/models", "partsB.modelCatalogue.models"],
          ["requests", "/admin/models/requests", "partsB.adminModelRequests.tab"],
        ] as const
      ).map(([id, href, label]) => (
        <Link
          key={id}
          href={href}
          className={tabClasses(active === id)}
          aria-current={active === id ? "page" : undefined}
        >
          {t(label)}
        </Link>
      ))}
    </Tabs>
  );
}

const STATUS_LABEL: Record<ModelRequestStatus, MessageKey> = {
  pending: "partsB.adminModelRequests.status.pending",
  approved: "partsB.adminModelRequests.status.approved",
  refused: "partsB.adminModelRequests.status.refused",
  withdrawn: "partsB.adminModelRequests.status.withdrawn",
};
const STATUSES = Object.keys(STATUS_LABEL) as ModelRequestStatus[];

/**
 * The requests for a model (ADR 0384), the newest first, a server page at a time (ADR 0206). An administrator
 * ticks the waiting ones and approves them for their project or for everyone, or refuses them with a reason.
 */
export function ModelRequestsPanel() {
  const { org, orgs } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const canDecide = (orgs ?? []).find((o) => o.slug === org)?.role === "org_admin";
  // The API keeps a request's data warning whatever the mode: a policy that is `off` restricts nothing (S106-26).
  const warned = useDataPolicyMode(org) !== "off";
  const [status, setStatus] = useState<ModelRequestStatus | "">("pending");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const requests = useInfiniteQuery({
    queryKey: ["model-requests", org, status],
    queryFn: ({ pageParam }) =>
      api.modelRequests(org, { status: status || undefined, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined),
    retry: false,
    enabled: canDecide,
  });

  if (!canDecide)
    return <p className="text-sm text-ink-muted">{t("partsB.adminModelRequests.adminOnly")}</p>;

  /** One call per request: those the API refuses (decided meanwhile) are named, the others are done. */
  async function decide(
    rows: ModelRequest[],
    call: (row: ModelRequest) => Promise<unknown>,
    done: MessageKey,
  ) {
    setError(null);
    setMessage(null);
    const refused: string[] = [];
    for (const row of rows) {
      try {
        await call(row);
      } catch (cause) {
        refused.push(
          `${row.display_name} (${row.project}): ${cause instanceof Error ? cause.message : String(cause)}`,
        );
      }
    }
    await Promise.all(
      ["model-requests", "model-catalogue", "usable-models"].map((key) =>
        client.invalidateQueries({ queryKey: [key, org] }),
      ),
    );
    if (refused.length) setError(refused.join(" — "));
    if (refused.length < rows.length)
      setMessage(t(done, { n: rows.length - refused.length }));
  }
  const approve = (rows: ModelRequest[], scope: "project" | "organisation") =>
    decide(
      rows,
      (row) => api.approveModelRequest(org, row.id, scope),
      "partsB.adminModelRequests.approved",
    );
  const settled = (rows: ModelRequest[]) => rows.some((r) => r.status !== "pending");
  const named = (rows: ModelRequest[]) =>
    [...new Set(rows.map((r) => r.display_name))].join(", ");

  const columns: DataColumn<ModelRequest>[] = [
    {
      key: "model",
      header: t("partsB.modelCatalogue.col.model"),
      cell: (row) => (
        <span className="block" data-verbatim>
          <span className="block">{row.display_name}</span>
          <span className="block font-mono text-xs text-ink-muted">{row.model_name}</span>
        </span>
      ),
      sortValue: (row) => row.display_name,
    },
    {
      key: "project",
      header: t("partsB.adminModelRequests.project"),
      cell: (row) => <span data-verbatim>{row.project}</span>,
      sortValue: (row) => row.project,
    },
    {
      key: "who",
      header: t("partsB.adminModelRequests.askedBy"),
      cell: (row) => (
        <span className="block text-xs">
          <span className="block" data-verbatim>
            {row.requested_by}
          </span>
          <span className="text-ink-muted">{shortDate(row.created_at)}</span>
        </span>
      ),
      sortValue: (row) => row.created_at,
    },
    {
      key: "reason",
      header: t("partsB.adminModelRequests.reason"),
      cell: (row) => (
        <span className="block max-w-md break-words text-xs">
          <span data-verbatim>{row.reason}</span>
          {warned && row.data_warning && (
            <span className="mt-1 block text-warn" data-testid={`warning-${row.id}`}>
              <Badge tone="warn">{t("partsB.adminModelRequests.dataWarning")}</Badge>{" "}
              <span data-verbatim>{row.data_warning}</span>
            </span>
          )}
        </span>
      ),
    },
  ];
  if (status !== "pending")
    columns.push({
      key: "decision",
      header: t("partsB.adminModelRequests.decision"),
      cell: (row) => (
        <span className="block text-xs" data-testid={`decision-${row.id}`}>
          <Badge tone={row.status === "approved" ? "ok" : row.status === "refused" ? "danger" : "neutral"} variant="soft">
            {t(STATUS_LABEL[row.status])}
          </Badge>{" "}
          {row.decision_scope && (
            <span>
              {t(
                row.decision_scope === "project"
                  ? "partsB.adminModelRequests.forProject"
                  : "partsB.adminModelRequests.forEveryone",
              )}
            </span>
          )}
          {row.decided_by && (
            <span className="block text-ink-muted">
              <span data-verbatim>{row.decided_by}</span> · {shortDate(row.decided_at)}
            </span>
          )}
          {row.decision_reason && (
            <span className="block break-words" data-verbatim>
              {row.decision_reason}
            </span>
          )}
        </span>
      ),
      sortValue: (row) => row.status,
    });

  return (
    <div className="space-y-3">
      <p className="max-w-3xl text-sm text-ink-muted">{t("partsB.adminModelRequests.intro")}</p>
      {message && (
        <p role="status" className="text-sm text-ink-muted">
          {message}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <Select
        aria-label={t("partsB.adminModelRequests.statusFilter")}
        value={status}
        onChange={(event) => setStatus(event.target.value as ModelRequestStatus | "")}
        className="w-48"
      >
        {STATUSES.map((s) => (
          <option key={s} value={s}>
            {t(STATUS_LABEL[s])}
          </option>
        ))}
        <option value="">{t("partsB.adminModelRequests.status.all")}</option>
      </Select>
      {!requests.data ? (
        <ReadState lecture={requests} quoi={t("partsB.adminModelRequests.readWhat")} />
      ) : (
        <DataTable
          // Another status is another list: its ticks and its page do not carry over.
          key={status}
          rows={requests.data.pages.flatMap((page) => page.items)}
          columns={columns}
          rowKey={(row) => row.id}
          rowHref={(row) => `/admin/models/${encodeURIComponent(row.entry_id)}`}
          searchText={(row) =>
            [row.display_name, row.model_name, row.project, row.requested_by, row.reason].join(" ")
          }
          more={{
            hasMore: requests.hasNextPage,
            loading: requests.isFetchingNextPage,
            load: () => requests.fetchNextPage(),
          }}
          bulkActions={
            status === "pending" || status === ""
              ? [
                  {
                    key: "project",
                    label: t("partsB.adminModelRequests.approveProject"),
                    disabled: settled,
                    run: (rows) => approve(rows, "project"),
                  },
                  {
                    key: "organisation",
                    label: t("partsB.adminModelRequests.approveEveryone"),
                    disabled: settled,
                    confirm: (rows) =>
                      t("partsB.adminModelRequests.everyoneQuestion", { models: named(rows) }),
                    run: (rows) => approve(rows, "organisation"),
                  },
                  {
                    key: "refuse",
                    label: t("partsB.adminModelRequests.refuse"),
                    tone: "danger",
                    disabled: settled,
                    confirm: (rows) =>
                      t("partsB.adminModelRequests.refuseQuestion", { models: named(rows) }),
                    reason: {
                      label: t("partsB.adminModelRequests.refuseReason"),
                      required: true,
                      maxLength: 500,
                    },
                    run: (rows, reason) =>
                      decide(
                        rows,
                        (row) => api.refuseModelRequest(org, row.id, reason ?? ""),
                        "partsB.adminModelRequests.refused",
                      ),
                  },
                ]
              : undefined
          }
          empty={t("partsB.adminModelRequests.empty")}
          caption={t("partsB.adminModelRequests.tab")}
        />
      )}
    </div>
  );
}
