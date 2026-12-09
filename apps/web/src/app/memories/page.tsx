// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Badge, ErrorNote } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { MemoryAbReportCard } from "@/components/memory-ab-report";
import { OrganisationMemoryStore } from "@/components/memory-store";
import { ProjectMemoriesCard } from "@/components/project-memories";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { shortDate } from "@/lib/format";
import { reachLabel } from "@/lib/memories";
import { useMessages } from "@/lib/i18n";
import { nextCursor, useEveryPage } from "@/lib/paging";
import { useSession } from "@/lib/session";
import type { MemoryStore } from "@/lib/types";

/**
 * The organisation's global memories (S40-11, ADR 0075): facts learned from work that every project of
 * their reach may read. An organisation administrator curates them; what agents write to one is a
 * proposal waiting for an administrator. A project's own memories are in the project. The list is the
 * console's table (rule A, ADR 0265): search, sortable columns, pages, a row opening the memory, Archive
 * and Restore on the ticked ones and New memory opening `/memories/new`, both an administrator's.
 * The card below the table lists the projects' memories, with whether their memory answers (#2776).
 */
export default function MemoriesPage() {
  const { org, me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  // Every page (ADR 0265 §6): the table searches, sorts and pages what it holds.
  const memories = useInfiniteQuery({
    queryKey: ["memories", org, "global", "pages"],
    queryFn: ({ pageParam }) =>
      api.memoriesPage(org, { scope: "global", cursor: pageParam, limit: 100 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  useEveryPage(memories);
  const rows = memories.data?.pages.flatMap((page) => page.items) ?? [];
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);

  const setStatus = async (rows: MemoryStore[], status: "active" | "archived") => {
    const result = await onEach(
      rows,
      (memory) => memory.slug,
      (memory) => api.updateMemory(org, memory.slug, { status }),
    );
    setOutcome(result);
    await client.invalidateQueries({ queryKey: ["memories", org] });
  };
  const archived = (memory: MemoryStore) => memory.status === "archived";
  // The memory's page offers Archive and Restore to an administrator only.
  const bulkActions: BulkAction<MemoryStore>[] = admin
    ? [
        {
          key: "restore",
          label: t("shell.memory.restore"),
          run: (rows) => setStatus(rows, "active"),
          disabled: (rows) => rows.some((memory) => !archived(memory)),
        },
        {
          key: "archive",
          label: t("shell.memory.archive"),
          tone: "danger",
          confirm: (rows) =>
            t("shell.memories.archiveQuestion", {
              n: rows.length,
              names: rows.map((memory) => memory.slug).join(", "),
            }),
          run: (rows) => setStatus(rows, "archived"),
          disabled: (rows) => rows.some(archived),
        },
      ]
    : [];

  const columns: DataColumn<MemoryStore>[] = [
    {
      key: "name",
      header: t("shell.memories.memory"),
      cell: (memory) => (
        <span className="flex flex-col">
          <span data-verbatim>{memory.display_name}</span>
          <span className="font-mono text-xs font-normal text-ink-muted">
            {memory.slug}
          </span>
        </span>
      ),
      sortValue: (memory) => memory.display_name,
    },
    {
      key: "reach",
      header: t("shell.memories.reach"),
      className: "text-xs",
      cell: (memory) => reachLabel(memory, { short: true }),
      sortValue: (memory) => reachLabel(memory, { short: true }),
    },
    {
      key: "status",
      header: t("shell.memories.status"),
      cell: (memory) => (
        <Badge tone={archived(memory) ? "neutral" : "ok"}>
          {archived(memory)
            ? t("shell.knowledge.stateArchived")
            : t("shell.knowledge.stateActive")}
        </Badge>
      ),
      sortValue: (memory) => memory.status ?? "active",
    },
    {
      key: "usedBy",
      header: t("shell.memories.usedBy"),
      className: "text-xs",
      cell: (memory) =>
        (memory.used_by ?? []).length === 0 ? (
          <span className="text-ink-muted">{t("shell.memories.noAgent")}</span>
        ) : (
          <span className="flex flex-wrap gap-x-2">
            {(memory.used_by ?? []).map((u) => (
              <Link
                key={u.agent}
                href={`/agents/${u.agent}`}
                className="underline"
              >
                {u.agent} v{u.version}
              </Link>
            ))}
          </span>
        ),
      sortValue: (memory) => (memory.used_by ?? []).length,
    },
    {
      key: "created",
      header: t("shell.memories.created"),
      cell: (memory) => (
        <span className="flex flex-col text-xs">
          <span>{memory.created_at ? shortDate(memory.created_at) : "—"}</span>
          {memory.created_by && (
            <span className="text-ink-muted">{memory.created_by}</span>
          )}
        </span>
      ),
      sortValue: (memory) => memory.created_at,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("shell.memories.title")}
          eyebrow={t("shell.memories.eyebrow")}
          description={t("shell.memories.description")}
        />
        <OrganisationMemoryStore org={org} />
      </div>
      <section className="space-y-3" aria-labelledby="org-memories">
        <h2 id="org-memories" className="text-lg font-semibold">
          {t("shell.memories.orgMemories")}
        </h2>
        {outcome && (
          <BulkOutcomeNote outcome={outcome} testId="memories-bulk-outcome" />
        )}
        {memories.error ? (
          <ErrorNote>{String(memories.error)}</ErrorNote>
        ) : !memories.data ? (
          <p className="text-sm text-ink-muted">{t("shell.memories.reading")}</p>
        ) : (
          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(memory) => memory.slug}
            searchText={(memory) =>
              [
                memory.slug,
                memory.display_name,
                memory.description ?? "",
                reachLabel(memory, { short: true }),
                ...(memory.projects ?? []),
                ...(memory.used_by ?? []).map((u) => u.agent),
                memory.status ?? "active",
              ].join(" ")
            }
            searchPlaceholder={t("shell.memories.search")}
            rowHref={(memory) => `/memories/${encodeURIComponent(memory.slug)}`}
            bulkActions={bulkActions}
            createHref={admin ? "/memories/new" : undefined}
            createLabel={t("shell.memories.newMemory")}
            caption={t("shell.memories.orgMemories")}
            testId="memories"
            rowTestId={(memory) => `memory-${memory.slug}`}
            initialSort={{ key: "name", direction: "asc" }}
            empty={
              <>
                <strong className="block">{t("shell.memories.none")}</strong>
                {admin
                  ? t("shell.memories.noneAdmin")
                  : t("shell.memories.noneOther")}
              </>
            }
          />
        )}
      </section>
      <ProjectMemoriesCard org={org} />
      <MemoryAbReportCard org={org} />
    </div>
  );
}
