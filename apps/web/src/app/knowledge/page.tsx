// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import {
  AttentionFilter,
  healthColumns,
} from "@/components/knowledge-health-columns";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { healthBadge, statusSummary, usedByLabel } from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

const FILTERS = [
  { id: "all", label: "shell.knowledge.filterAll" },
  { id: "org", label: "shell.knowledge.filterOrg" },
  { id: "projects", label: "shell.knowledge.filterProject" },
  { id: "groups", label: "shell.knowledge.filterGroup" },
] as const satisfies readonly { id: string; label: MessageKey }[];
type Filter = (typeof FILTERS)[number]["id"];

/** The `?scope=` of the address, when it names a filter. */
function filterFromUrl(): Filter {
  if (typeof window === "undefined") return "all";
  const wanted = new URLSearchParams(window.location.search).get("scope");
  return FILTERS.some((f) => f.id === wanted) ? (wanted as Filter) : "all";
}

/** Whether `?health=attention` asks for the bases that need a person only. */
function attentionFromUrl(): boolean {
  if (typeof window === "undefined") return false;
  return (
    new URLSearchParams(window.location.search).get("health") === "attention"
  );
}

/** What the server says the caller may do; a row without the answer is left to the server to refuse. */
function may(base: KnowledgeBase, action: "edit" | "archive"): boolean {
  return base.can ? Boolean(base.can[action]) : true;
}

/** The outcome of a gesture on several bases: how many it did, and each refusal with its reason. */
interface Outcome {
  done: number;
  refused: { slug: string; reason: string }[];
}

async function onEach(
  bases: KnowledgeBase[],
  gesture: (base: KnowledgeBase) => Promise<unknown>,
): Promise<Outcome> {
  const settled = await Promise.allSettled(bases.map(gesture));
  const refused = settled.flatMap((result, index) =>
    result.status === "rejected"
      ? [
          {
            slug: bases[index]?.slug ?? "",
            reason:
              result.reason instanceof Error
                ? result.reason.message
                : String(result.reason),
          },
        ]
      : [],
  );
  return { done: bases.length - refused.length, refused };
}

/**
 * Knowledge bases (ADR 0051): a corpus a human curates — an architecture framework, a security
 * policy — converted to markdown and served to agents read-only. Not the memory, which holds what
 * agents learned from work. The list is the console's table (rule A, ADR 0265): search, pages, sort,
 * ticks with Sync now, Archive and Restore at the top, and Create opening `/knowledge/new`.
 */
export default function KnowledgePage() {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const [filter, setFilter] = useState<Filter>(filterFromUrl);
  const [attention, setAttention] = useState(attentionFromUrl);
  const [archiving, setArchiving] = useState<KnowledgeBase[] | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // The whole list: the table searches, sorts and pages what it was given (ADR 0265 §6).
  const bases = useQuery({
    queryKey: ["knowledge", org, "all"],
    queryFn: () => api.knowledgeBases(org),
  });
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const projectNames = Object.fromEntries(
    (projects.data?.items ?? []).map((p) => [p.slug, p.name]),
  );
  const all = bases.data ?? [];
  const scoped =
    filter === "all" ? all : all.filter((base) => base.scope === filter);
  const shown = attention
    ? scoped.filter((base) => healthBadge(base).attention)
    : scoped;

  function pick(next: Filter) {
    setFilter(next);
    const url = new URL(window.location.href);
    if (next === "all") url.searchParams.delete("scope");
    else url.searchParams.set("scope", next);
    window.history.replaceState(null, "", url);
  }

  function keepAttention(next: boolean) {
    setAttention(next);
    const url = new URL(window.location.href);
    if (next) url.searchParams.set("health", "attention");
    else url.searchParams.delete("health");
    window.history.replaceState(null, "", url);
  }

  async function settle(result: Outcome) {
    setOutcome(result);
    await client.invalidateQueries({ queryKey: ["knowledge", org] });
  }

  const archive = (rows: KnowledgeBase[]) =>
    onEach(rows, (base) =>
      api.updateKnowledgeBase(org, base.slug, { status: "archived" }),
    );

  const bulkActions: BulkAction<KnowledgeBase>[] = [
    {
      key: "sync",
      label: t("shell.knowledge.syncNow"),
      run: async (rows) =>
        settle(
          await onEach(rows, (base) => api.syncKnowledgeBase(org, base.slug)),
        ),
      disabled: (rows) => rows.some((base) => !may(base, "edit")),
    },
    {
      key: "restore",
      label: t("shell.knowledge.restore"),
      run: async (rows) =>
        settle(
          await onEach(rows, (base) =>
            api.updateKnowledgeBase(org, base.slug, { status: "active" }),
          ),
        ),
      disabled: (rows) =>
        rows.some(
          (base) => base.status !== "archived" || !may(base, "archive"),
        ),
    },
    {
      key: "archive",
      label: t("shell.knowledge.archive"),
      tone: "danger",
      // Archiving takes a base away from every agent and conversation: it is confirmed first.
      run: (rows) => {
        setOutcome(null);
        setArchiving(rows);
      },
      disabled: (rows) =>
        rows.some(
          (base) => base.status === "archived" || !may(base, "archive"),
        ),
    },
  ];

  const columns: DataColumn<KnowledgeBase>[] = [
    {
      key: "name",
      header: t("shell.knowledge.base"),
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
      key: "usedBy",
      header: t("shell.knowledge.usedBy"),
      cell: (base) =>
        base.scope === "projects" ? (
          <UsedByProjects
            base={base.slug}
            projects={base.projects ?? []}
            names={projectNames}
          />
        ) : (
          usedByLabel(base)
        ),
      sortValue: (base) => base.scope,
      className: "text-xs",
    },
    {
      key: "servedAs",
      header: t("shell.knowledge.servedAs"),
      cell: (base) => base.serving_mode,
      sortValue: (base) => base.serving_mode,
      className: "text-xs",
    },
    {
      key: "documents",
      header: t("shell.knowledge.documents"),
      cell: (base) => statusSummary(base.documents_by_status),
      sortValue: (base) => base.document_count ?? 0,
      className: "text-xs",
    },
    {
      key: "sources",
      header: t("shell.knowledge.sources"),
      cell: (base) => base.sources_count ?? 0,
      sortValue: (base) => base.sources_count ?? 0,
      className: "text-xs",
    },
    {
      key: "lastSync",
      header: t("shell.knowledge.lastSync"),
      cell: (base) =>
        base.last_synced_at ? (
          <span className="text-xs" title={shortDate(base.last_synced_at)}>
            {relative(base.last_synced_at)}
          </span>
        ) : (
          <span className="text-xs text-ink-muted">
            {t("shell.knowledge.neverSynced")}
          </span>
        ),
      sortValue: (base) => base.last_synced_at,
    },
    {
      key: "created",
      header: t("shell.knowledge.created"),
      cell: (base) => (
        <span className="flex flex-col text-xs">
          <span>{shortDate(base.created_at)}</span>
          {base.created_by && (
            <span className="text-ink-muted">{base.created_by}</span>
          )}
        </span>
      ),
      sortValue: (base) => base.created_at,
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
      <div className="space-y-2">
        <OrgPageHeader
          title={t("shell.knowledge.title")}
          eyebrow={t("shell.knowledge.eyebrow")}
          description={
            <>
              {t("shell.knowledge.descBefore")}{" "}
              <em>{t("shell.knowledge.descFiles")}</em>
              {t("shell.knowledge.descMiddle")}{" "}
              <em>{t("shell.knowledge.descIndex")}</em>{" "}
              {t("shell.knowledge.descAfter")}
            </>
          }
        />
      </div>
      <Card title={t("shell.knowledge.bases")}>
        {bases.error ? (
          <ErrorNote>{String(bases.error)}</ErrorNote>
        ) : !bases.data ? (
          <p className="text-sm text-ink-muted">
            {t("shell.knowledge.reading")}
          </p>
        ) : (
          <div className="space-y-3" data-testid="knowledge-bases">
            {archiving && (
              <Confirmation
                question={t("shell.knowledge.archiveQuestion", {
                  n: archiving.length,
                  names: archiving.map((base) => base.slug).join(", "),
                })}
                confirmer={t("shell.knowledge.archive")}
                action={async () => {
                  const result = await archive(archiving);
                  setArchiving(null);
                  await settle(result);
                }}
                onAnnuler={() => setArchiving(null)}
              />
            )}
            {outcome && (
              <div
                role="status"
                className="space-y-1 text-sm"
                data-testid="knowledge-bulk-outcome"
              >
                <p>{t("shell.knowledge.bulkDone", { n: outcome.done })}</p>
                {outcome.refused.map((one) => (
                  <ErrorNote key={one.slug}>
                    {t("shell.knowledge.bulkRefused", {
                      slug: one.slug,
                      reason: one.reason,
                    })}
                  </ErrorNote>
                ))}
              </div>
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
                  base.scope,
                  ...(base.projects ?? []),
                  ...(base.groups ?? []),
                  base.created_by ?? "",
                  base.status,
                ].join(" ")
              }
              searchPlaceholder={t("shell.knowledge.search")}
              rowHref={(base) => `/knowledge/${encodeURIComponent(base.slug)}`}
              bulkActions={bulkActions}
              createHref="/knowledge/new"
              createLabel={t("shell.knowledge.createButton")}
              caption={t("shell.knowledge.bases")}
              initialSort={{ key: "name", direction: "asc" }}
              empty={
                attention && scoped.length > 0 ? (
                  t("shell.knowledge.noneToFix")
                ) : filter === "all" ? (
                  <>
                    <strong>{t("shell.knowledge.none")}</strong>{" "}
                    {t("shell.knowledge.noneBody")}
                  </>
                ) : (
                  t("shell.knowledge.noneInScope")
                )
              }
              toolbar={
                <div
                  role="group"
                  aria-label={t("shell.knowledge.filterLabel")}
                  className="flex flex-wrap gap-2"
                >
                  {FILTERS.map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      aria-pressed={filter === f.id}
                      onClick={() => pick(f.id)}
                      className={buttonClasses(
                        filter === f.id ? "primary" : "ghost",
                        "sm",
                      )}
                    >
                      {t(f.label)}
                    </button>
                  ))}
                  <AttentionFilter
                    bases={scoped}
                    pressed={attention}
                    onChange={keepAttention}
                  />
                </div>
              }
            />
          </div>
        )}
      </Card>
    </div>
  );
}

/**
 * The projects a base serves, as links, three at most: past that the first two and how many more,
 * linking to the base's page where they are all named. A row never grows with the organisation.
 */
function UsedByProjects({
  base,
  projects,
  names,
}: {
  base: string;
  projects: string[];
  names: Record<string, string>;
}) {
  const shown = projects.length <= 3 ? projects : projects.slice(0, 2);
  const more = projects.length - shown.length;
  const { t } = useMessages();
  return (
    <span className="flex flex-wrap gap-x-2" data-testid={`used-by-${base}`}>
      {shown.map((p) => (
        <Link
          key={p}
          href={`/p/${encodeURIComponent(p)}/knowledge`}
          className="underline"
        >
          {names[p] ?? p}
        </Link>
      ))}
      {more > 0 && (
        <Link href={`/knowledge/${base}`} className="text-ink-muted underline">
          {t("shell.knowledge.andMore", { count: more })}
        </Link>
      )}
    </span>
  );
}
