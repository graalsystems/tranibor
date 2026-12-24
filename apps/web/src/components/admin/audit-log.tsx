// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { OutcomeBadge } from "@/components/admin/audit/outcome-badge";
import { CopyButton } from "@/components/ask/message-actions";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Button, Card, ErrorNote, Input, ReadState, Select, StateBadge } from "@/components/ui";
import { api } from "@/lib/api";
import {
  FAMILIES,
  FAMILY_LABELS,
  actionLabel,
  outcomeOf,
  shortId,
  targetName,
  type AuditEntry,
} from "@/lib/audit";
import { versCsv } from "@/lib/csv";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/** A local day's first and last instants, as the API's UTC date-times. */
const startOfDay = (day: string) => (day ? new Date(`${day}T00:00:00`).toISOString() : "");
const endOfDay = (day: string) => (day ? new Date(`${day}T23:59:59.999`).toISOString() : "");

/**
 * The audit log (OR-1204A-admin-audit, ADR 0265; OR-1209-audit, ADR 0276): a list the API pages by cursor, newest
 * first. Each row shows the trace's id and opens the entry's own page, whose display depends on the action. The
 * actor (by id or e-mail), the action family, the kind of target and the dates filter on the server; the search
 * box finds words in the entries loaded so far, and Next on the last loaded page asks the server for the
 * following one. It is a log: no tick, no gesture, no Create. The API returns only the organisations where one
 * REALLY may read it (`audit:read`). `person` narrows it to what one person did or had done to them: the
 * member's page links here with it, since it shows the last entries only.
 */
export function AuditLog({ person = "" }: { person?: string }) {
  const { t } = useMessages();
  const empty = { actor: "", target_type: "", action: "", since: "", until: "" };
  const [form, setForm] = useState(empty);
  const [filters, setFilters] = useState(empty);
  const pages = useInfiniteQuery({
    queryKey: ["audit", filters, person],
    queryFn: ({ pageParam }) =>
      api.audit({
        ...filters,
        ...(person && { person }),
        since: startOfDay(filters.since),
        until: endOfDay(filters.until),
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) =>
      lastPage.meta.has_more ? (lastPage.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const severalOrganisations = new Set(rows.map((e) => e.org ?? "")).size > 1;

  function exportCsv() {
    const csv = versCsv(
      ["id", "when", "org", "actor_kind", "actor_id", "actor_email", "action", "target_type", "target_id"],
      rows.map((e) => [e.id, e.ts, e.org, e.actor_kind, e.actor_id, e.actor_email, e.action, e.target_type, e.target_id]),
    );
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    link.download = "audit.csv";
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const columns: DataColumn<AuditEntry>[] = [
    {
      key: "trace",
      header: t("admin.audit.trace"),
      cell: (e) => (
        <code className="text-xs" title={e.id} data-verbatim>
          {shortId(e.id)}
        </code>
      ),
      sortValue: (e) => e.id,
    },
    {
      key: "copy",
      header: t("admin.audit.copyId"),
      cell: (e) => <CopyButton text={e.id} />,
    },
    {
      key: "when",
      header: t("admin.calls.when"),
      cell: (e) => <span title={e.ts}>{shortDate(e.ts)}</span>,
      sortValue: (e) => e.ts,
    },
    {
      key: "actor",
      header: t("admin.audit.actor"),
      cell: (e) => (
        <>
          <StateBadge state={e.actor_kind} display={e.actor_kind} kind="work" />{" "}
          <span data-verbatim title={e.actor_id ?? undefined}>
            {e.actor_name || e.actor_email || e.actor_id || "—"}
          </span>
        </>
      ),
      sortValue: (e) => e.actor_name || e.actor_email || e.actor_id,
    },
    {
      key: "action",
      header: t("admin.audit.action"),
      cell: (e) => (
        <>
          <span>{actionLabel(t, e.action)}</span>
          <br />
          <code className="text-xs text-ink-muted">{e.action}</code>
        </>
      ),
      sortValue: (e) => e.action,
    },
    {
      key: "target",
      header: t("admin.audit.target"),
      cell: (e) => (
        <span title={e.target_id ?? undefined}>
          {e.target_type} <span data-verbatim>{targetName(e)}</span>
        </span>
      ),
      sortValue: (e) => e.target_type,
    },
    {
      key: "outcome",
      header: t("admin.audit.outcome"),
      cell: (e) => <OutcomeBadge entry={e} />,
      sortValue: (e) => outcomeOf(e),
    },
    ...(severalOrganisations
      ? [
          {
            key: "org",
            header: t("admin.audit.organisation"),
            cell: (e: AuditEntry) => <span data-verbatim>{e.org ?? t("admin.audit.platform")}</span>,
            sortValue: (e: AuditEntry) => e.org,
          } satisfies DataColumn<AuditEntry>,
        ]
      : []),
  ];

  const set = (key: keyof typeof empty) => (event: { target: { value: string } }) =>
    setForm((before) => ({ ...before, [key]: event.target.value }));

  return (
    <Card title={t("admin.audit.title")}>
      <div className="space-y-3">
        {person && (
          <p className="flex flex-wrap gap-x-3 text-sm" data-testid="audit-person">
            <span>{t("admin.audit.onePerson")}</span>
            <Link href={`/admin/members/${encodeURIComponent(person)}`}>{t("admin.audit.theirPage")}</Link>
            <Link href="/admin/audit">{t("admin.audit.everyone")}</Link>
          </p>
        )}
        <form
          className="flex flex-wrap items-end gap-2 text-sm"
          aria-label={t("admin.audit.filters")}
          onSubmit={(event) => {
            event.preventDefault();
            setFilters({
              actor: form.actor.trim(),
              target_type: form.target_type.trim(),
              action: form.action,
              since: form.since,
              until: form.until,
            });
          }}
        >
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.audit.actor")}</span>
            <Input
              value={form.actor}
              onChange={set("actor")}
              placeholder={t("admin.audit.actorPlaceholder")}
              className="w-auto"
            />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.audit.filter.family")}</span>
            <Select value={form.action} onChange={set("action")} className="w-auto">
              <option value="">{t("admin.audit.filter.allFamilies")}</option>
              {FAMILIES.map((family) => (
                <option key={family.prefix} value={family.prefix}>
                  {t(FAMILY_LABELS[family.key])} — {family.prefix}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.audit.targetType")}</span>
            <Input
              value={form.target_type}
              onChange={set("target_type")}
              placeholder={t("admin.audit.targetPlaceholder")}
              className="w-auto"
            />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.audit.filter.since")}</span>
            <Input type="date" value={form.since} onChange={set("since")} className="w-auto" />
          </label>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.audit.filter.until")}</span>
            <Input type="date" value={form.until} onChange={set("until")} className="w-auto" />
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
            rowHref={(e) => `/admin/audit/${encodeURIComponent(e.id)}`}
            searchText={(e) =>
              [
                e.id,
                e.actor_kind,
                e.actor_id,
                e.actor_name,
                e.actor_email,
                e.action,
                actionLabel(t, e.action),
                e.target_type,
                e.target_id,
                typeof e.payload?.name === "string" ? e.payload.name : null,
              ]
                .filter(Boolean)
                .join(" ")
            }
            searchPlaceholder={t("admin.audit.search")}
            toolbar={
              <Button size="sm" onClick={exportCsv} disabled={rows.length === 0}>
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
