// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Button,
  Card,
  ErrorNote,
  Input,
  ReadState,
  StateBadge,
} from "@/components/ui";
import { api } from "@/lib/api";
import { versCsv } from "@/lib/csv";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { AuditPage } from "@/lib/types";

type AuditEntry = AuditPage["items"][number];

/**
 * The audit log (OR-1204A-admin-audit, ADR 0265): a list the API pages by cursor, newest first. The actor and
 * the kind of target filter on the server; the search box finds words in the entries loaded so far, and Next on
 * the last loaded page asks the server for the following one. It is a log: no tick, no gesture, no Create, and
 * no entry has a page of its own. The API returns only the organisations where one REALLY may read it
 * (`audit:read`).
 */
export function AuditLog() {
  const { t } = useMessages();
  const [actor, setActor] = useState("");
  const [target, setTarget] = useState("");
  const [filters, setFilters] = useState({ actor: "", target_type: "" });
  const pages = useInfiniteQuery({
    queryKey: ["audit", filters],
    queryFn: ({ pageParam }) =>
      api.audit({ ...filters, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) =>
      lastPage.meta.has_more
        ? (lastPage.meta.next_cursor ?? undefined)
        : undefined,
  });
  const rows = pages.data?.pages.flatMap((page) => page.items) ?? [];

  function exportCsv() {
    const csv = versCsv(
      ["when", "actor_kind", "actor", "action", "target_type", "target_id"],
      rows.map((e) => [
        e.ts,
        e.actor_kind,
        e.actor_id,
        e.action,
        e.target_type,
        e.target_id,
      ]),
    );
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([csv], { type: "text/csv;charset=utf-8" }),
    );
    link.download = "audit.csv";
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const columns: DataColumn<AuditEntry>[] = [
    {
      key: "when",
      header: t("admin.calls.when"),
      cell: (e) => shortDate(e.ts),
      sortValue: (e) => e.ts,
    },
    {
      key: "actor",
      header: t("admin.audit.actor"),
      cell: (e) => (
        <>
          <StateBadge state={e.actor_kind} display={e.actor_kind} kind="work" />{" "}
          <span data-verbatim>{e.actor_id ?? "—"}</span>
        </>
      ),
      sortValue: (e) => e.actor_id,
    },
    {
      key: "action",
      header: t("admin.audit.action"),
      cell: (e) => <code className="text-xs">{e.action}</code>,
      sortValue: (e) => e.action,
    },
    {
      key: "target",
      header: t("admin.audit.target"),
      cell: (e) => (
        <span title={e.target_id ?? undefined}>
          {e.target_type}
          {e.target_id ? ` ${e.target_id.slice(0, 8)}` : ""}
        </span>
      ),
      sortValue: (e) => e.target_type,
    },
  ];

  return (
    <Card title={t("admin.audit.title")}>
      <div className="space-y-3">
        <form
          className="flex flex-wrap items-end gap-2 text-sm"
          aria-label={t("admin.audit.filters")}
          onSubmit={(event) => {
            event.preventDefault();
            setFilters({ actor: actor.trim(), target_type: target.trim() });
          }}
        >
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.audit.actor")}
            </span>
            <Input
              value={actor}
              onChange={(event) => setActor(event.target.value)}
              placeholder={t("admin.audit.actorPlaceholder")}
              className="w-auto"
            />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.audit.targetType")}
            </span>
            <Input
              value={target}
              onChange={(event) => setTarget(event.target.value)}
              placeholder={t("admin.audit.targetPlaceholder")}
              className="w-auto"
            />
          </label>
          <Button size="sm" type="submit">
            {t("admin.gatewayKeys.filter")}
          </Button>
        </form>
        {pages.error ? (
          <ErrorNote>{String(pages.error)}</ErrorNote>
        ) : !pages.data ? (
          <ReadState lecture={pages} quoi={t("admin.audit.entries")} />
        ) : (
          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(e) => e.id}
            searchText={(e) =>
              [e.actor_kind, e.actor_id, e.action, e.target_type, e.target_id]
                .filter(Boolean)
                .join(" ")
            }
            searchPlaceholder={t("admin.audit.search")}
            toolbar={
              <Button
                size="sm"
                onClick={exportCsv}
                disabled={rows.length === 0}
              >
                {t("admin.audit.export", { count: rows.length })}
              </Button>
            }
            empty={t("admin.audit.none")}
            caption={t("admin.audit.entries")}
            more={{
              hasMore: Boolean(pages.hasNextPage),
              loading: pages.isFetchingNextPage,
              load: () => pages.fetchNextPage(),
            }}
          />
        )}
      </div>
    </Card>
  );
}
