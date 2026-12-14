// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ClipboardCheck } from "lucide-react";
import Link from "next/link";
import { Popover } from "@/components/popover";
import { LEGENDE } from "@/components/ui";
import { assistantsApi, type WaitingItem, type WaitingList } from "@/lib/assistants-api";
import { sayPhrase } from "@/components/ask/phrase";
import { useMessages, type Locale } from "@/lib/i18n";

/** How often what waits is read again: it is cheap, and a decision taken elsewhere should not linger. */
export const WAITING_REFRESH_MS = 60_000;

/** What needs the person's OK in the organisation (`GET /me/waiting`, S63-57): one read for the badge, the popover and the strip. */
export function useWaiting(org: string, enabled = true) {
  return useQuery<WaitingList>({
    queryKey: ["me-waiting", org],
    queryFn: () => assistantsApi.waiting(org),
    enabled,
    refetchInterval: WAITING_REFRESH_MS,
    staleTime: 15_000,
  });
}

/**
 * How long ago `at` was, in the person's language: minutes under an hour ("12 min ago", never "in 0 hours"),
 * hours under a day, then days. A moment under a minute reads "now".
 */
export function since(locale: Locale, at: string, now: number = Date.now()): string {
  const minutes = Math.floor((now - new Date(at).getTime()) / 60_000);
  if (minutes < 1) return new Intl.RelativeTimeFormat(locale, { numeric: "auto" }).format(0, "second");
  if (minutes < 60) return new Intl.RelativeTimeFormat(locale, { style: "short" }).format(-minutes, "minute");
  const format = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  if (minutes < 1440) return format.format(-Math.floor(minutes / 60), "hour");
  return format.format(-Math.floor(minutes / 1440), "day");
}

/** The things that need the person's OK, each opening the place where they answer it; `onChoose` runs when one is chosen. */
export function WaitingItems({ list, max, onChoose }: { list: WaitingList; max?: number; onChoose?: () => void }) {
  const { t, locale } = useMessages();
  const shown = max === undefined ? list.items : list.items.slice(0, max);
  if (list.count === 0) return <p className="text-sm text-ink-muted">{t("ask.home.needsOkNone")}</p>;
  return (
    <div className="space-y-2">
      <ul className="space-y-1">
        {shown.map((item: WaitingItem) => (
          <li key={`${item.source}:${item.id}`}>
            <Link
              href={item.open_path}
              onClick={onChoose}
              className="flex flex-col gap-0.5 rounded px-2 py-1.5 text-sm text-ink no-underline hover:bg-surface-muted"
            >
              <span className="line-clamp-2">{sayPhrase(t, item.what_phrase, item.what, locale)}</span>
              <span className="text-xs text-ink-muted">
                {t(`ask.home.source.${item.source}`)} · {t("ask.home.since", { when: since(locale, item.since) })}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {list.count > shown.length && (
        <p className="px-2 text-xs text-ink-muted">{t("ask.home.needsOkMore", { n: list.count - shown.length })}</p>
      )}
    </div>
  );
}

/**
 * The count of what needs the person's OK, in the top bar on every page; a click opens the list in a popover.
 * Nothing is drawn while nothing waits, and nothing while the first read is on its way. Choosing an item closes
 * the popover: the top bar stays mounted across the navigation it starts.
 */
export function WaitingBadge({ org }: { org: string }) {
  const { t } = useMessages();
  const waiting = useWaiting(org);
  const list = waiting.data;
  if (!list || list.count === 0) return null;
  const label = t("ask.home.needsOkCount", { count: list.count });
  return (
    <Popover
      label={t("ask.home.needsOk")}
      className="w-80 max-w-[calc(100vw-2rem)]"
      trigger={
        <button
          type="button"
          className="inline-flex min-h-7 items-center gap-1.5 rounded px-2 text-xs text-ink hover:bg-surface-muted pointer-coarse:min-h-11"
        >
          <ClipboardCheck aria-hidden className="size-4" strokeWidth={1.75} />
          {/* The name is the content (no aria-label to disagree with the visible count: axe's label-content-name-mismatch). */}
          <span className="sr-only">{label}</span>
          <span
            aria-hidden
            className="inline-flex min-w-5 items-center justify-center rounded-pill bg-primary px-1.5 font-mono text-[11px] tabular-nums text-primary-foreground"
          >
            {list.count}
          </span>
        </button>
      }
    >
      {(close) => (
        <>
          <h2 className={`mb-2 px-2 ${LEGENDE}`}>{t("ask.home.needsOk")}</h2>
          <WaitingItems list={list} onChoose={close} />
        </>
      )}
    </Popover>
  );
}
