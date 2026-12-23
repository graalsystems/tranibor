// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { ErrorNote, StateBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { STORED_MAX } from "@/lib/recents";
import { useRecents } from "@/lib/use-recents";
import { AutomationsColumn, useMyAutomations } from "./automations-column";

/** Each column lists this many rows. */
export const COLUMN_ROWS = 5;
/** Knowledge is filled up from the organisation's bases when fewer than this many were visited. */
export const KNOWLEDGE_MIN = 3;

export function Column({
  id,
  title,
  allHref,
  children,
}: {
  id: string;
  title: string;
  allHref: string;
  children: ReactNode;
}) {
  const { t } = useMessages();
  return (
    <section aria-labelledby={id} className="min-w-0 space-y-3">
      <div className="flex items-baseline justify-between gap-3 border-b border-line pb-2">
        <h2 id={id} className="text-sm text-ink">
          {title}
        </h2>
        <Link
          href={allHref}
          aria-label={t("home.col.allAria", { what: title })}
          className="text-xs text-ink-muted hover:text-ink"
        >
          {t("home.col.all")}
        </Link>
      </div>
      {children}
    </section>
  );
}

function Row({
  href,
  title,
  detail,
  aside,
}: {
  href: string;
  title: string;
  detail: string;
  aside?: ReactNode;
}) {
  return (
    <li>
      <Link
        href={href}
        className="flex min-w-0 items-center justify-between gap-3 rounded px-2 py-1.5 no-underline hover:bg-surface-muted pointer-coarse:min-h-11"
      >
        <span className="min-w-0">
          <span className="block truncate text-sm text-ink" data-verbatim>
            {title}
          </span>
          <span className="block truncate text-xs text-ink-muted">
            {detail}
          </span>
        </span>
        {aside}
      </Link>
    </li>
  );
}

function State({
  loading,
  error,
  empty,
  emptyKey,
}: {
  loading: boolean;
  error: unknown;
  empty: boolean;
  emptyKey: MessageKey;
}) {
  const { t } = useMessages();
  if (error) return <ErrorNote>{(error as Error).message}</ErrorNote>;
  if (loading)
    return <p className="text-sm text-ink-muted">{t("home.col.loading")}</p>;
  if (empty) return <p className="text-sm text-ink-muted">{t(emptyKey)}</p>;
  return null;
}

function DiscussionsColumn() {
  const { t } = useMessages();
  const list = useQuery({
    queryKey: ["my-conversations", "home"],
    queryFn: () => assistantsApi.myConversations({ limit: 12 }),
  });
  const rows = [...(list.data?.items ?? [])]
    .sort(
      (a, b) => Date.parse(b.last_activity_at) - Date.parse(a.last_activity_at),
    )
    .slice(0, COLUMN_ROWS);
  return (
    <Column
      id="home-col-discussions"
      title={t("ask.discussions")}
      allHref="/ask"
    >
      <State
        loading={list.isLoading}
        error={list.error}
        empty={list.data !== undefined && rows.length === 0}
        emptyKey="home.col.noDiscussions"
      />
      <ul className="space-y-0.5">
        {rows.map((d) => (
          <Row
            key={d.id}
            href={`/ask/${encodeURIComponent(d.id)}`}
            title={d.title?.trim() || t("home.untitled")}
            detail={relative(d.last_activity_at)}
          />
        ))}
      </ul>
    </Column>
  );
}

function ProjectsColumn({ org }: { org: string }) {
  const { t } = useMessages();
  const visits = useRecents(STORED_MAX).filter((v) => v.kind === "project");
  const list = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  // The recents are most recent first: a lower index is a later visit; a project never opened ranks last.
  const rank = (slug: string) => {
    const index = visits.findIndex((v) => v.href === `/p/${slug}`);
    return index < 0 ? Number.MAX_SAFE_INTEGER : index;
  };
  // Visited projects first (latest visit first), the rest in the order the API gave them. An archived project is
  // not one to pick up: it stays off the home even when it was opened lately.
  const rows = (list.data?.items ?? [])
    .filter((p) => p.status !== "archived")
    .sort((a, b) => rank(a.slug) - rank(b.slug))
    .slice(0, COLUMN_ROWS);
  return (
    <Column
      id="home-col-projects"
      title={t("home.col.projects")}
      allHref="/projects"
    >
      <State
        loading={list.isLoading}
        error={list.error}
        empty={list.data !== undefined && rows.length === 0}
        emptyKey="home.col.noProjects"
      />
      <ul className="space-y-0.5">
        {rows.map((p) => (
          <Row
            key={p.id}
            href={`/p/${encodeURIComponent(p.slug)}`}
            title={p.name}
            detail={t("home.col.projectActive", {
              n: p.stats?.active_work_items ?? 0,
            })}
            aside={
              <StateBadge
                state={p.status}
                display={p.status}
                kind={p.status === "active" ? "terminal" : "wait"}
              />
            }
          />
        ))}
      </ul>
    </Column>
  );
}

function KnowledgeColumn({ org }: { org: string }) {
  const { t } = useMessages();
  const visits = useRecents(STORED_MAX).filter((v) => v.kind === "knowledge");
  const needMore = visits.length < KNOWLEDGE_MIN;
  const bases = useQuery({
    queryKey: ["knowledge", org, "all"],
    queryFn: () => api.knowledgeBases(org),
    enabled: needMore,
  });
  const rows: { href: string; name: string; detail: string }[] = visits.map((v) => ({
    href: v.href,
    name: v.name,
    detail: v.at ? relative(v.at) : t("home.kind.knowledge"),
  }));
  if (needMore) {
    for (const base of bases.data ?? []) {
      if (rows.length >= COLUMN_ROWS) break;
      const href = `/knowledge/${base.slug}`;
      if (rows.some((r) => r.href === href)) continue;
      rows.push({
        href,
        name: base.name,
        detail: t("home.col.baseDocs", { n: base.document_count ?? 0 }),
      });
    }
  }
  const shown = rows.slice(0, COLUMN_ROWS);
  const waiting = needMore && bases.isLoading;
  return (
    <Column
      id="home-col-knowledge"
      title={t("home.col.knowledge")}
      allHref="/knowledge"
    >
      <State
        loading={waiting && shown.length === 0}
        error={bases.error && shown.length === 0 ? bases.error : null}
        empty={shown.length === 0 && !waiting && !bases.error}
        emptyKey="home.col.noKnowledge"
      />
      <ul className="space-y-0.5">
        {shown.map((r) => (
          <Row
            key={r.href}
            href={r.href}
            title={r.name}
            detail={r.detail}
          />
        ))}
      </ul>
    </Column>
  );
}

/**
 * The columns under the recents: discussions, projects, knowledge, and the person's automations when they have some
 * (S108-04): three or four across, one under `md`.
 */
export function HomeColumns({ org }: { org: string }) {
  const automations = useMyAutomations();
  return (
    <div className={automations.length ? "grid gap-8 md:grid-cols-2 lg:grid-cols-4" : "grid gap-8 md:grid-cols-3"}>
      <DiscussionsColumn />
      <ProjectsColumn org={org} />
      <KnowledgeColumn org={org} />
      {automations.length > 0 && <AutomationsColumn rows={automations} />}
    </div>
  );
}
