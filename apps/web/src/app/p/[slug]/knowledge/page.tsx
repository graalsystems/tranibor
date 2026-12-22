// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import {
  AttentionFilter,
  healthColumns,
} from "@/components/knowledge-health-columns";
import { rich } from "@/components/project/rich";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  alsoServedToProject,
  healthBadge,
  managesKnowledgeOf,
  ownedByProject,
  servedToProject,
  statusSummary,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { KnowledgeBase } from "@/lib/types";

/** Where a base served to the project comes from: its own, an organisation base naming it, or everyone's. */
type Source = "own" | "also" | "org";

const SOURCE_LABEL: Record<Source, MessageKey> = {
  own: "project.knowledgePage.sourceOwn",
  also: "project.knowledgePage.sourceAlso",
  org: "project.knowledgePage.sourceOrg",
};

const FILTERS = ["all", "own", "also", "org"] as const;
type Filter = (typeof FILTERS)[number];
const FILTER_LABEL: Record<Filter, MessageKey> = {
  all: "project.knowledgePage.filterAll",
  own: "project.knowledgePage.sourceOwn",
  also: "project.knowledgePage.sourceAlso",
  org: "project.knowledgePage.sourceOrg",
};

function sourceOf(base: KnowledgeBase, slug: string): Source {
  if (ownedByProject(base, slug)) return "own";
  if (alsoServedToProject(base, slug)) return "also";
  return "org";
}

/** What the server says the caller may do; a row without the answer is left to the server to refuse. */
function may(base: KnowledgeBase, action: "edit" | "archive"): boolean {
  return base.can ? Boolean(base.can[action]) : true;
}

/**
 * A project's knowledge (S39-14; rule A, ADR 0265): what its runs are served, in one table — its own
 * bases, the organisation's bases that name it, and the organisation-wide ones — with where each comes
 * from, how it is served, its documents, its state and when it changed; searchable, sortable, in pages,
 * filtered by source. The project's own bases are synced, archived (confirmed first) or restored from
 * the ticks; the others are curated in the organisation's registry. Create opens
 * `/p/<slug>/knowledge/new`, which scopes the base to this project by construction.
 */
export default function ProjectKnowledgePage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { me, org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  // Same key as the registry and the agent builder: one request for all three.
  const bases = useQuery({
    queryKey: ["knowledge", org],
    queryFn: () => api.knowledgeBases(org),
  });
  const canCreate = managesKnowledgeOf(me?.memberships ?? [], org, slug);
  const [filter, setFilter] = useState<Filter>("all");
  const [attention, setAttention] = useState(false);
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const name = project.data?.name ?? slug;

  const served = (bases.data ?? []).filter((b) => servedToProject(b, slug));
  const sourced =
    filter === "all"
      ? served
      : served.filter((b) => sourceOf(b, slug) === filter);
  const shown = attention
    ? sourced.filter((b) => healthBadge(b).attention)
    : sourced;
  const notOwn = (rows: KnowledgeBase[]) =>
    rows.some((b) => !ownedByProject(b, slug));

  async function settle(
    rows: KnowledgeBase[],
    gesture: (b: KnowledgeBase) => Promise<unknown>,
  ) {
    setOutcome(null);
    setOutcome(await onEach(rows, (b) => b.slug, gesture));
    await client.invalidateQueries({ queryKey: ["knowledge", org] });
  }

  const bulkActions: BulkAction<KnowledgeBase>[] = [
    {
      key: "sync",
      label: t("shell.knowledge.syncNow"),
      run: (rows) => settle(rows, (b) => api.syncKnowledgeBase(org, b.slug)),
      disabled: (rows) => notOwn(rows) || rows.some((b) => !may(b, "edit")),
    },
    {
      key: "restore",
      label: t("shell.knowledge.restore"),
      run: (rows) =>
        settle(rows, (b) =>
          api.updateKnowledgeBase(org, b.slug, { status: "active" }),
        ),
      disabled: (rows) =>
        notOwn(rows) ||
        rows.some((b) => b.status !== "archived" || !may(b, "archive")),
    },
    {
      key: "archive",
      label: t("shell.knowledge.archive"),
      tone: "danger",
      // Archiving takes a base away from every run and conversation of the project: it is confirmed first.
      confirm: (rows) =>
        t("shell.knowledge.archiveQuestion", {
          n: rows.length,
          names: rows.map((b) => b.slug).join(", "),
        }),
      run: (rows) =>
        settle(rows, (b) =>
          api.updateKnowledgeBase(org, b.slug, { status: "archived" }),
        ),
      disabled: (rows) =>
        notOwn(rows) ||
        rows.some((b) => b.status === "archived" || !may(b, "archive")),
    },
  ];

  const columns: DataColumn<KnowledgeBase>[] = [
    {
      key: "name",
      header: t("project.knowledgePage.base"),
      cell: (base) => (
        <span className="flex flex-col">
          <span>{base.name}</span>
          <span className="font-mono text-xs font-normal text-ink-muted">
            {base.slug}
          </span>
        </span>
      ),
      sortValue: (base) => base.name,
    },
    ...healthColumns(t),
    {
      key: "source",
      header: t("project.knowledgePage.source"),
      cell: (base) => t(SOURCE_LABEL[sourceOf(base, slug)]),
      sortValue: (base) => sourceOf(base, slug),
      className: "text-xs",
    },
    {
      key: "servedAs",
      header: t("project.knowledgePage.servedAs"),
      cell: (base) => base.serving_mode,
      sortValue: (base) => base.serving_mode,
      className: "text-xs",
    },
    {
      key: "documents",
      header: t("project.knowledgePage.documents"),
      cell: (base) => statusSummary(base.documents_by_status),
      sortValue: (base) => base.document_count ?? 0,
      className: "text-xs",
    },
    {
      key: "updated",
      header: t("shell.knowledge.updated"),
      cell: (base) => (
        <span className="text-xs" title={shortDate(base.updated_at)}>
          {relative(base.updated_at)}
        </span>
      ),
      sortValue: (base) => base.updated_at,
    },
  ];

  return (
    <div className="space-y-6">
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("project.knowledgePage.intro", { name })}
      </p>
      <Card title={t("project.knowledgePage.served")}>
        {bases.error ? (
          <ErrorNote>{String(bases.error)}</ErrorNote>
        ) : !bases.data ? (
          <p className="text-sm text-ink-muted">
            {t("project.knowledgePage.reading")}
          </p>
        ) : (
          <div className="space-y-3" data-testid="project-knowledge">
            {outcome && (
              <BulkOutcomeNote
                outcome={outcome}
                testId="project-knowledge-outcome"
              />
            )}
            <DataTable
              rows={shown}
              columns={columns}
              rowKey={(base) => base.slug}
              searchText={(base) =>
                [
                  base.slug,
                  base.name,
                  base.description ?? "",
                  t(SOURCE_LABEL[sourceOf(base, slug)]),
                  base.serving_mode,
                  base.status,
                ].join(" ")
              }
              searchPlaceholder={t("shell.knowledge.search")}
              rowHref={(base) =>
                `/p/${encodeURIComponent(slug)}/knowledge/${encodeURIComponent(base.slug)}`
              }
              bulkActions={canCreate ? bulkActions : undefined}
              createHref={
                canCreate
                  ? `/p/${encodeURIComponent(slug)}/knowledge/new`
                  : undefined
              }
              createLabel={t("project.knowledgePage.new")}
              caption={t("project.knowledgePage.served")}
              initialSort={{ key: "name", direction: "asc" }}
              empty={
                attention && sourced.length > 0 ? (
                  t("shell.knowledge.noneToFix")
                ) : filter === "all" ? (
                  <>
                    <strong>{t("project.knowledgePage.noOwnTitle")}</strong>{" "}
                    {canCreate
                      ? t("project.knowledgePage.createOne")
                      : t("project.knowledgePage.askOwner")}
                  </>
                ) : (
                  t("shell.knowledge.noneInScope")
                )
              }
              toolbar={
                <div
                  role="group"
                  aria-label={t("project.knowledgePage.filterLabel")}
                  className="flex flex-wrap gap-2"
                >
                  {FILTERS.map((f) => (
                    <button
                      key={f}
                      type="button"
                      aria-pressed={filter === f}
                      onClick={() => setFilter(f)}
                      className={buttonClasses(
                        filter === f ? "primary" : "ghost",
                        "sm",
                      )}
                    >
                      {t(FILTER_LABEL[f])}
                    </button>
                  ))}
                  <AttentionFilter
                    bases={sourced}
                    pressed={attention}
                    onChange={setAttention}
                  />
                </div>
              }
            />
            <p className="text-xs text-ink-muted">
              {rich(t("project.knowledgePage.curated"), {
                registry: (
                  <Link href="/knowledge" className="underline">
                    {t("project.knowledgePage.registry")}
                  </Link>
                ),
              })}
            </p>
          </div>
        )}
      </Card>
    </div>
  );
}
