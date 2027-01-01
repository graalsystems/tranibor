// SPDX-License-Identifier: Apache-2.0
"use client";

/** The partner's customers (S112-34): one row per installation, searched and filtered by the server. */
import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import type { AppInstallation, AppInstallationPage } from "@tranibor/contracts/api";
import { DataTable, type DataColumn } from "@/components/data-table";
import { buttonClasses, Empty, Input, ReadState, Select } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { customerHref, ProjectAccess, StatusBadge } from "./common";
import { Quiet, ThisMonth, UsageDownload } from "./usage";

/** On a phone the row keeps who, the status and what waits; the rest is on the customer's page. */
const WIDE = "hidden md:table-cell";
const STATUSES = ["incomplete", "ready", "suspended"] as const;

/** "field/desk: 12 on 1.3.0, 3 on 1.4.0", of all the customers; the app is named when there are several. */
function Versions({ versions }: { versions: AppInstallationPage["versions"] }) {
  const { t } = useMessages();
  const apps = [...new Set(versions.map((v) => v.app))];
  if (apps.length === 0) return null;
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 text-sm" data-testid="apps-versions">
      <span className="text-ink-muted">{t("appsAdmin.versions")}</span>
      {apps.map((app) => (
        <span key={app}>
          {apps.length > 1 && <span data-verbatim>{`${app}: `}</span>}
          {versions
            .filter((v) => v.app === app)
            .map((v) => t("appsAdmin.versionCount", { n: v.installations, version: v.version }))
            .join(", ")}
        </span>
      ))}
      <Link href="/admin/apps/updates" className="underline">
        {t("appsAdmin.update")}
      </Link>
    </div>
  );
}

export function CustomersList({ org }: { org: string }) {
  const { t } = useMessages();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [app, setApp] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    const wait = setTimeout(() => setQ(text.trim()), 250);
    return () => clearTimeout(wait);
  }, [text]);
  const list = useInfiniteQuery({
    queryKey: ["apps", org, "list", q, app, status],
    queryFn: ({ pageParam }) =>
      orgAppApi.installations(org, {
        q: q || undefined,
        app: app || undefined,
        status: status || undefined,
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    placeholderData: keepPreviousData,
  });
  const rows = (list.data?.pages ?? []).flatMap((page) => page.items);
  const versions = list.data?.pages[0]?.versions ?? [];
  const filtered = Boolean(q || app || status);
  const add = (
    <Link href="/admin/apps/new" className={buttonClasses("accent", "md")}>
      {t("appsAdmin.addCustomer")}
    </Link>
  );

  if (!list.data) return <ReadState lecture={list} quoi={t("appsAdmin.reading")} />;
  if (rows.length === 0 && !filtered)
    return (
      <Empty title={t("appsAdmin.emptyTitle")} action={add}>
        {t("appsAdmin.empty")}{" "}
        <Link href="/library/plugins" className="underline">
          {t("appsAdmin.getPlugins")}
        </Link>
      </Empty>
    );

  const columns: DataColumn<AppInstallation>[] = [
    {
      key: "customer",
      header: t("appsAdmin.col.customer"),
      cell: (row) => (
        <>
          {/* The table makes the row, and this first cell, the link to the customer (`rowHref`). */}
          <span className="font-medium" data-verbatim>
            {row.customer}
          </span>
          {row.reference && (
            <span className="block text-xs text-ink-muted" data-verbatim>
              {row.reference}
            </span>
          )}
        </>
      ),
    },
    { key: "app", className: WIDE, header: t("appsAdmin.col.app"), cell: (row) => <span data-verbatim>{`${row.plugin}/${row.app}`}</span> },
    { key: "version", className: WIDE, header: t("appsAdmin.col.version"), cell: (row) => <span data-verbatim>{row.version}</span> },
    { key: "people", className: WIDE, header: t("appsAdmin.col.people"), align: "right", cell: (row) => row.people },
    { key: "status", header: t("appsAdmin.col.status"), cell: (row) => <StatusBadge status={row.status} /> },
    {
      key: "waiting",
      header: t("appsAdmin.col.waiting"),
      cell: (row) => (row.waiting_since ? relative(row.waiting_since) : t("appsAdmin.none")),
    },
    {
      key: "held",
      header: t("appsAdmin.col.held"),
      cell: (row) => {
        if (!row.held) return t("appsAdmin.none");
        const words = t("appsAdmin.heldCount", { n: row.held });
        // The approvals are the project's: without a role on it, the count is said and nothing is linked.
        return row.may_open ? (
          <Link href={`/inbox?project=${encodeURIComponent(row.project.slug)}`} className="underline" title={t("appsAdmin.heldHelp")}>
            {words}
          </Link>
        ) : (
          <span title={t("appsAdmin.heldHelp")}>{words}</span>
        );
      },
    },
    {
      key: "activity",
      header: t("appsAdmin.col.activity"),
      cell: (row) => (
        <>
          {row.last_seen_at ? relative(row.last_seen_at) : t("appsAdmin.never")}
          <Quiet installation={row} />
        </>
      ),
    },
    { key: "usage", className: WIDE, header: t("appsAdmin.usage.thisMonth"), cell: (row) => <ThisMonth usage={row.usage} /> },
    { key: "project", header: t("appsAdmin.col.project"), cell: (row) => <ProjectAccess installation={row} /> },
  ];

  return (
    <div className="space-y-3">
      <Versions versions={versions} />
      <UsageDownload org={org} />
      <ReadState lecture={list} quoi={t("appsAdmin.reading")} />
      <DataTable
        caption={t("appsAdmin.customers")}
        testId="apps-table"
        rowTestId={() => "apps-row"}
        rows={rows}
        rowKey={(row) => row.slug}
        rowHref={(row) => customerHref(row.slug)}
        columns={columns}
        empty={t("appsAdmin.noMatch")}
        more={{ hasMore: list.hasNextPage, loading: list.isFetchingNextPage, load: () => list.fetchNextPage() }}
        toolbar={
          <>
            <Input
              type="search"
              className="w-56"
              aria-label={t("appsAdmin.search")}
              placeholder={t("appsAdmin.search")}
              maxLength={200}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            <Select
              className="w-auto"
              aria-label={t("appsAdmin.appFilter")}
              value={app}
              onChange={(event) => setApp(event.target.value)}
            >
              <option value="">{t("appsAdmin.anyApp")}</option>
              {[...new Set(versions.map((v) => v.app))].map((each) => (
                <option key={each} value={each}>
                  {each}
                </option>
              ))}
            </Select>
            <Select
              className="w-auto"
              aria-label={t("appsAdmin.statusFilter")}
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="">{t("appsAdmin.anyStatus")}</option>
              {STATUSES.map((each) => (
                <option key={each} value={each}>
                  {t(`appsAdmin.status.${each}`)}
                </option>
              ))}
            </Select>
            {add}
          </>
        }
      />
    </div>
  );
}
