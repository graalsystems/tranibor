// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { MessageSquare, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import {
  Badge,
  buttonClasses,
  Empty,
  ErrorNote,
  IconTile,
} from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { KIND_ICONS } from "@/components/shell/recent-icons";
import { STORED_MAX, type Recent, type RecentKind } from "@/lib/recents";
import { useRecents } from "@/lib/use-recents";
import { useWithoutArchivedProjects } from "@/lib/archived-projects";
import type { Hue } from "@/lib/workflow-hue";
import type { ConversationSummary } from "@tranibor/contracts/api";

/** The list shows this many cards. */
export const PICK_UP_MAX = 6;

export type PickUpKind = "discussion" | RecentKind;
/** The chips: the three kinds the home is about; agents, skills and assistants show under All only. */
export type PickUpFilter = "all" | "discussion" | "project" | "knowledge";
export const PICK_UP_FILTERS: readonly PickUpFilter[] = [
  "all",
  "discussion",
  "project",
  "knowledge",
];

export interface PickUpItem {
  key: string;
  kind: PickUpKind;
  title: string;
  /** The line under the title: what the discussion is about. Null: the kind says it. */
  context: string | null;
  /** When it was last active or opened; null for a visit recorded before the time was kept (it sorts last). */
  at: string | null;
  href: string;
  needsOk: boolean;
  pinned: boolean;
}

/** The kind's icon and hue: identity, never status (ADR 0120). */
const LOOK: Record<PickUpKind, { icon: LucideIcon; hue: Hue }> = {
  discussion: { icon: MessageSquare, hue: 2 },
  project: { icon: KIND_ICONS.project, hue: 1 },
  knowledge: { icon: KIND_ICONS.knowledge, hue: 5 },
  agent: { icon: KIND_ICONS.agent, hue: 3 },
  skill: { icon: KIND_ICONS.skill, hue: 4 },
  assistant: { icon: KIND_ICONS.assistant, hue: 6 },
};

/**
 * The discussions (API) and the visits (this browser) as one list, most recent first, narrowed to a kind
 * by `filter`, cut at `max`. Pure: the page only draws it.
 */
export function mergePickUp(
  discussions: readonly ConversationSummary[],
  visits: readonly Recent[],
  filter: PickUpFilter,
  untitled: string,
  max: number = PICK_UP_MAX,
): PickUpItem[] {
  const items: PickUpItem[] = [
    ...discussions.map((d): PickUpItem => ({
      key: `discussion:${d.id}`,
      kind: "discussion",
      title: d.title?.trim() || untitled,
      context: d.scope_name ?? null,
      at: d.last_activity_at,
      href: `/ask/${encodeURIComponent(d.id)}`,
      needsOk: d.needs_ok === true,
      pinned: d.pinned === true,
    })),
    ...visits.map((v): PickUpItem => ({
      key: `${v.kind}:${v.href}`,
      kind: v.kind,
      title: v.name,
      context: null,
      at: v.at ?? null,
      href: v.href,
      needsOk: false,
      pinned: false,
    })),
  ];
  return items
    .filter((item) => filter === "all" || item.kind === filter)
    .sort((a, b) => timeOf(b) - timeOf(a))
    .slice(0, max);
}

function timeOf(item: PickUpItem): number {
  const t = item.at ? Date.parse(item.at) : NaN;
  return Number.isNaN(t) ? 0 : t;
}

/** "Pick up where you left off": the latest discussions, projects and knowledge bases, with filter chips. */
export function PickUp() {
  const { t } = useMessages();
  const [filter, setFilter] = useState<PickUpFilter>("all");
  const visits = useWithoutArchivedProjects(useRecents(STORED_MAX));
  const discussions = useQuery({
    queryKey: ["my-conversations", "home"],
    queryFn: () => assistantsApi.myConversations({ limit: 12 }),
  });
  const items = mergePickUp(
    discussions.data?.items ?? [],
    visits,
    filter,
    t("home.untitled"),
  );
  const brandNew =
    discussions.data !== undefined &&
    (discussions.data.items ?? []).length === 0 &&
    visits.length === 0;

  return (
    <section aria-labelledby="home-recent-title" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="home-recent-title" className="text-sm text-ink">
          {t("home.recent.title")}
        </h2>
        {!brandNew && (
          <div
            role="group"
            aria-label={t("home.recent.filters")}
            className="flex flex-wrap gap-1.5"
          >
            {PICK_UP_FILTERS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={filter === value}
                onClick={() => setFilter(value)}
                className={cn(
                  "rounded-pill border px-3 py-1 text-xs transition-colors pointer-coarse:min-h-11",
                  filter === value
                    ? "border-ink bg-inverse text-inverse-ink"
                    : "border-line text-ink-muted hover:bg-surface-muted hover:text-ink",
                )}
              >
                {value === "discussion" ? t("ask.discussions") : t(`home.recent.filter.${value}`)}
              </button>
            ))}
          </div>
        )}
      </div>

      {discussions.error && visits.length === 0 && (
        <ErrorNote>{(discussions.error as Error).message}</ErrorNote>
      )}
      {discussions.isLoading && visits.length === 0 && (
        <p className="text-sm text-ink-muted">{t("home.recent.loading")}</p>
      )}
      {brandNew && (
        <Empty
          icon={MessageSquare}
          hue={2}
          title={t("home.recent.emptyTitle")}
          action={
            <Link href="/projects" className={buttonClasses("secondary", "sm")}>
              {t("home.recent.emptyAction")}
            </Link>
          }
        >
          {t("home.recent.emptyBody")}
        </Empty>
      )}
      {!brandNew &&
        items.length === 0 &&
        !discussions.isLoading &&
        !discussions.error && (
          <p className="text-sm text-ink-muted">
            {t("home.recent.noneFiltered")}
          </p>
        )}
      {items.length > 0 && (
        <ul
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
          data-testid="pick-up-list"
        >
          {items.map((item) => (
            <li key={item.key} className="min-w-0">
              <PickUpCard item={item} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function PickUpCard({ item }: { item: PickUpItem }) {
  const { t } = useMessages();
  const look = LOOK[item.kind];
  return (
    <Link
      href={item.href}
      className="raised flex h-full min-w-0 flex-col gap-2 rounded-md border border-line p-4 no-underline transition-colors duration-200 ease-standard hover:border-line-strong"
    >
      <span className="flex min-w-0 items-center gap-2.5">
        <IconTile icon={look.icon} hue={look.hue} size="md" />
        <span className="sr-only">{t(`home.kind.${item.kind}`)}: </span>
        <span className="truncate text-sm font-medium text-ink" data-verbatim>
          {item.title}
        </span>
      </span>
      <span className="truncate text-xs text-ink-muted">
        {item.context ?? t(`home.kind.${item.kind}`)}
      </span>
      <span className="mt-auto flex flex-wrap items-center gap-2 pt-1 text-xs text-ink-muted">
        {item.at && <span>{relative(item.at)}</span>}
        {item.needsOk && <Badge tone="accent">{t("home.badge.needsOk")}</Badge>}
        {item.pinned && <Badge>{t("home.badge.pinned")}</Badge>}
      </span>
    </Link>
  );
}
