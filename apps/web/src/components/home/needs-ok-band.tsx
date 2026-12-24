// SPDX-License-Identifier: Apache-2.0
"use client";

import { ClipboardCheck } from "lucide-react";
import Link from "next/link";
import { useWaiting } from "@/components/ask/waiting";
import { buttonClasses, Card } from "@/components/ui";
import { relative } from "@/lib/format";
import { sayPhrase } from "@/components/ask/phrase";
import { useMessages } from "@/lib/i18n";

/** The band shows this many of what waits; "See all" goes to the inbox. */
export const BAND_ITEMS = 3;

/** What needs the person's OK: up to three cards that open the place where they answer. Nothing at all while nothing waits. */
export function NeedsOkBand({ org }: { org: string }) {
  const { t, locale } = useMessages();
  const waiting = useWaiting(org);
  const list = waiting.data;
  // Nothing drawn while nothing waits, and nothing on a reply without its list (the band shows items, not a bare count).
  if (!list || list.count === 0 || !Array.isArray(list.items) || list.items.length === 0) return null;
  return (
    <section
      aria-labelledby="home-ok-title"
      className="space-y-3"
      data-testid="needs-ok-band"
    >
      <div className="flex items-center justify-between gap-3">
        <h2
          id="home-ok-title"
          className="flex items-center gap-2 text-sm text-ink"
        >
          <ClipboardCheck
            aria-hidden
            className="size-4 text-primary-text"
            strokeWidth={1.75}
          />
          {t("ask.home.needsOk")}
        </h2>
        <Link href="/inbox" className={buttonClasses("secondary", "sm")}>
          {t("home.ok.seeAll", { n: list.count })}
        </Link>
      </div>
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {list.items.slice(0, BAND_ITEMS).map((item) => (
          <li key={`${item.source}:${item.id}`} className="min-w-0">
            <Link href={item.open_path} className="block h-full no-underline">
              <Card
                interactive
                padding="sm"
                className="h-full border-primary-line"
                eyebrow={t(`ask.home.source.${item.source}`)}
              >
                <p className="line-clamp-2 text-sm text-ink">{sayPhrase(t, item.what_phrase, item.what, locale)}</p>
                {(item.where?.work_item_key || item.where?.project_slug) && (
                  <p className="mt-2 flex min-w-0 gap-1 text-xs text-ink-muted" data-testid="needs-ok-where">
                    {item.where.work_item_key && (
                      <span className="max-w-[60%] shrink-0 truncate font-mono" data-verbatim>
                        {item.where.work_item_key}
                      </span>
                    )}
                    {item.where.work_item_key && item.where.project_slug && <span aria-hidden>·</span>}
                    {item.where.project_slug && (
                      <span className="min-w-0 truncate" title={item.where.project_slug} data-verbatim>
                        {item.where.project_slug}
                      </span>
                    )}
                  </p>
                )}
                <p className="mt-1 text-xs text-ink-muted">
                  {t("ask.home.since", { when: relative(item.since) })}
                </p>
              </Card>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
