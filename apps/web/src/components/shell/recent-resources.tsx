// SPDX-License-Identifier: Apache-2.0
"use client";

import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import { useId } from "react";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useWithoutArchivedProjects } from "@/lib/archived-projects";
import { SHOWN_MAX, STORED_MAX, type RecentKind } from "@/lib/recents";
import { useRecents } from "@/lib/use-recents";
import { NAV_CAPTION } from "./nav-caption";
import { KIND_ICONS } from "./recent-icons";

/**
 * The resources the person opened lately (at most `SHOWN_MAX`): their kind's icon and their name, each a link; an
 * archived project is left out. A section of its own after the Work group, captioned like the groups, so the work's
 * entries stay together (owner review of 2026-12-22: wedged under Ask, they split the group in two). The icons sit on
 * the axis of the tiles above and the names on their labels' line. Nothing when there are none, and nothing in the
 * folded rail (no room for names). `compact` is the sidebar's density; the menu panel below 1280 px uses 44 px targets.
 */
export function RecentResources({ pathname, compact }: { pathname: string; compact: boolean }) {
  const { t } = useMessages();
  const items = useWithoutArchivedProjects(useRecents(STORED_MAX)).slice(0, SHOWN_MAX);
  const titleId = useId();
  if (items.length === 0) return null;
  return (
    <div className={cn(compact ? "mb-5 rail:hidden" : "mt-4")} data-testid="recent-resources">
      <p id={titleId} className={NAV_CAPTION}>
        {t("shell.nav.recent")}
      </p>
      <ul aria-labelledby={titleId} className="space-y-0.5">
        {items.map((item) => {
          const Icon: LucideIcon = KIND_ICONS[item.kind as RecentKind];
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                title={item.name}
                className={cn(
                  "flex items-center rounded-nav-item no-underline",
                  compact ? "h-8 gap-2.5 px-1.5 text-[13px] pointer-coarse:min-h-11" : "min-h-11 gap-3 px-2 text-sm",
                  active ? "bg-surface-muted font-medium text-ink" : "text-ink-muted hover:bg-surface-muted/60 hover:text-ink",
                )}
              >
                {/* As wide as a tile: the icon on the tiles' axis, the name on the labels' line. */}
                <span className="grid w-[26px] shrink-0 place-items-center">
                  <Icon aria-hidden className="size-4" strokeWidth={1.75} />
                </span>
                <span data-verbatim className="min-w-0 truncate">
                  {item.name}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
