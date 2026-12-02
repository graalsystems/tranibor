// SPDX-License-Identifier: Apache-2.0
/**
 * "Prepare my answer" (S63-64, ADR 0163 amended): the requests that wait for the person, offered under the
 * discussion. The click only sends a message through the discussion's own send path; the assistant may then
 * leave a DRAFT (`draft_decision`), and the person decides with their own click on the decision bar.
 */
"use client";

import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/** How many waiting requests are listed at once. */
const SHOWN = 3;

export function PrepareAnswer({ onPrepare, disabled }: { onPrepare: (key: string) => void; disabled?: boolean }) {
  const { t } = useMessages();
  const pending = useQuery({ queryKey: ["me-pending"], queryFn: () => api.myPending() });
  const waiting = (pending.data?.items ?? [])
    .filter((p) => p.kind === "human_step" && p.where.work_item_key)
    .slice(0, SHOWN);
  if (waiting.length === 0) return null;
  return (
    <div className="space-y-1 text-sm" data-testid="prepare-answer">
      <p className="text-ink-muted">{t("ask.decision.waiting")}</p>
      <ul className="space-y-1">
        {waiting.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2">
            <span>
              <span className="font-medium">{p.where.work_item_key}</span> {p.what}
            </span>
            <Button disabled={disabled} onClick={() => onPrepare(p.where.work_item_key as string)}>
              {t("ask.decision.prepare")}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
