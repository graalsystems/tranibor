// SPDX-License-Identifier: Apache-2.0
"use client";

import { ClipboardCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { sayPhrase } from "@/components/ask/phrase";
import { since, useWaiting } from "@/components/ask/waiting";
import { ProposalCard } from "@/components/event-rules/event-rules";
import { Card, ReadState } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** The band shows this many of what waits; the inbox holds the rest. */
export const SPACE_WAITING_ITEMS = 5;

/**
 * What waits for the person (`GET /me/waiting`, the list of the header's badge), at the top of My space (ADR 0348,
 * "What the person sees"). A proposal one of their event rules filed is answered here, Confirm or Refuse: the
 * waiting list's link to it is `/space?proposal=<id>` (it named `/me/pending`, a page the console never had), and
 * that proposal is drawn first even when it is not among the first ones. Anything else opens where it is answered.
 */
export function SpaceWaiting({ org, proposal }: { org: string; proposal?: string | null }) {
  const { t, locale } = useMessages();
  const waiting = useWaiting(org);
  const asked = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (proposal) asked.current?.scrollIntoView?.({ block: "start" });
  }, [proposal]);
  const list = waiting.data;
  const items = Array.isArray(list?.items) ? list.items : [];
  const shown = items.slice(0, SPACE_WAITING_ITEMS);
  // The proposal the link named, first: it may be past the first ones, or already decided (its card says so).
  const others = shown.filter((item) => !(item.source === "event_proposal" && item.id === proposal));
  const askedTitle = items.find((item) => item.source === "event_proposal" && item.id === proposal)?.what;
  const count = list?.count ?? 0;
  return (
    <Card
      title={t("shell.space.waitingTitle", { n: count })}
      icon={ClipboardCheck}
      hue={1}
      action={
        count > shown.length ? (
          <Link href="/inbox" className="text-xs text-ink-muted hover:text-ink">
            {t("shell.space.waitingAll")}
          </Link>
        ) : undefined
      }
    >
      <div className="space-y-3" data-testid="space-waiting">
        {proposal && (
          <div ref={asked} data-testid="space-waiting-asked">
            <ProposalCard id={proposal} title={askedTitle ?? t("shell.space.waitingProposal")} />
          </div>
        )}
        {!list ? (
          <ReadState lecture={waiting} quoi={t("shell.space.waitingReading")} />
        ) : count === 0 && !proposal ? (
          <p className="text-sm text-ink-muted">{t("shell.space.waitingNone")}</p>
        ) : (
          <ul className="space-y-2">
            {others.map((item) =>
              item.source === "event_proposal" ? (
                <li key={`${item.source}:${item.id}`}>
                  <ProposalCard id={item.id} title={item.what} />
                </li>
              ) : (
                <li key={`${item.source}:${item.id}`}>
                  <Link
                    href={item.open_path}
                    className="flex flex-col gap-0.5 rounded px-2 py-1.5 text-sm text-ink no-underline hover:bg-surface-muted"
                  >
                    <span className="line-clamp-2">{sayPhrase(t, item.what_phrase, item.what, locale)}</span>
                    <span className="text-xs text-ink-muted">
                      {t(`ask.home.source.${item.source}`)} · {t("ask.home.since", { when: since(locale, item.since) })}
                    </span>
                  </Link>
                </li>
              ),
            )}
          </ul>
        )}
      </div>
    </Card>
  );
}
