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
import { KIND_ICONS } from "./recent-icons";

/**
 * The resources the person opened lately, under Ask (at most five): their kind's icon and their name, each a
 * link; an archived project is left out. Nothing when there are none, and nothing in the folded rail (no room for names). `compact` is the
 * sidebar's density; the menu panel below 1280 px uses 44 px targets.
 */
export function RecentResources({ pathname, compact }: { pathname: string; compact: boolean }) {
  const { t } = useMessages();
  const items = useWithoutArchivedProjects(useRecents(STORED_MAX)).slice(0, SHOWN_MAX);
  const titleId = useId();
  if (items.length === 0) return null;
  return (
    <div className={cn("mt-1", compact && "rail:hidden")} data-testid="recent-resources">
      <p id={titleId} className="px-2 pb-1 text-[11px] font-medium text-ink-muted">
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
                className={cn(
                  "flex items-center gap-2 rounded-nav-item no-underline",
                  compact ? "h-8 px-1.5 text-[13px] pointer-coarse:min-h-11" : "min-h-11 px-2 text-sm",
                  active ? "bg-surface-muted font-medium text-ink" : "text-ink-muted hover:bg-surface-muted/60 hover:text-ink",
                )}
              >
                <Icon aria-hidden className="size-4 shrink-0" strokeWidth={1.75} />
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
