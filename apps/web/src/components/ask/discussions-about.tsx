// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Card } from "@/components/ui";
import { discussionsAbout } from "@/lib/ask-api";
import { focusKey, type Focus } from "@/lib/ask-focus";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useAskPanel } from "./ask-panel";

/**
 * "Your discussions about this" (S63-56), on a project or a ticket page: the person's own discussions about
 * it, newest first (`GET /me/conversations?scope_kind&scope_ref`); each opens in the Ask panel.
 */
export function DiscussionsAbout({ focus }: { focus: Exclude<Focus, { kind: "organisation" }> }) {
  const { t } = useMessages();
  const { openPanel } = useAskPanel();
  const list = useQuery({ queryKey: ["discussions-about", focusKey(focus)], queryFn: () => discussionsAbout(focus) });
  const items = list.data?.items ?? [];
  return (
    <Card eyebrow={t("ask.title")} title={t("ask.aboutThisTitle")}>
      {list.error ? (
        <p className="text-sm text-ink-muted">{t("ask.aboutThisFailed")}</p>
      ) : list.isLoading ? (
        <p className="text-sm text-ink-muted">{t("ask.aboutThisLoading")}</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("ask.aboutThisNone")}</p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                onClick={() => openPanel({ discussion: c.id })}
                className="flex w-full items-baseline justify-between gap-3 py-2 text-left text-sm hover:text-accent"
              >
                <span className="min-w-0 truncate">{c.title ?? t("ask.untitled")}</span>
                <span className="shrink-0 text-xs text-ink-muted">{relative(c.last_activity_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
