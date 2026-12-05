// SPDX-License-Identifier: Apache-2.0
/**
 * "Prepare my answer" (S63-64, ADR 0163 amended): the requests that wait for the person, offered under the
 * discussion. The click only sends a message through the discussion's own send path; the assistant may then
 * leave a DRAFT (`draft_decision`), and the person decides with their own click on the decision bar.
 *
 * S63-91: one compact bar above the box ("3 waiting for your decision"), folded until opened; each request is
 * one line, its ticket and what is asked in plain words (`plainWaiting`: a machine's reason is never shown raw,
 * its text stays behind "Details"), with its button. The list holds every request the bar counts, and scrolls.
 */
"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { PendingItem } from "@/lib/types";
import { plainWaiting } from "@/lib/waiting-reason";

export function PrepareAnswer({ onPrepare, disabled }: { onPrepare: (key: string) => void; disabled?: boolean }) {
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const listId = useId();
  const pending = useQuery({ queryKey: ["me-pending"], queryFn: () => api.myPending() });
  const waiting = (pending.data?.items ?? []).filter((p) => p.kind === "human_step" && p.where.work_item_key);
  if (waiting.length === 0) return null;
  return (
    <div className="overflow-hidden rounded-md border border-line bg-raised text-sm shadow-raised" data-testid="prepare-answer">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-ink hover:bg-surface-muted pointer-coarse:min-h-11"
      >
        <span aria-hidden className="size-2 shrink-0 rounded-full bg-waiting" />
        <span className="flex-1 font-medium">{t("ask.decision.waitingCount", { n: waiting.length })}</span>
        <ChevronDown size={15} aria-hidden className={cn("text-ink-muted transition-transform duration-150", open && "rotate-180")} />
      </button>
      {open && (
        <ul id={listId} className="max-h-64 divide-y divide-line overflow-y-auto border-t border-line">
          {/* Every one the bar counts: the list scrolls rather than hide some (a count with no way to the rest). */}
          {waiting.map((p) => (
            <WaitingLine key={p.id} item={p} disabled={disabled} onPrepare={onPrepare} />
          ))}
        </ul>
      )}
    </div>
  );
}

function WaitingLine({ item, disabled, onPrepare }: { item: PendingItem; disabled?: boolean; onPrepare: (key: string) => void }) {
  const { t } = useMessages();
  const [details, setDetails] = useState(false);
  const detailId = useId();
  const key = item.where.work_item_key as string;
  const plain = plainWaiting(item.what);
  return (
    <li className="px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="shrink-0 font-mono text-xs text-ink-muted" data-verbatim>
          {key}
        </span>
        {/* Never cut: the sentence keeps at least 14rem of a line and wraps; on a narrow screen the buttons go under it. */}
        <span className="min-w-0 flex-[1_1_14rem] break-words" data-testid="waiting-what">
          {plain.key ? t(plain.key) : item.what}
        </span>
        {plain.detail && (
          <button
            type="button"
            aria-expanded={details}
            aria-controls={detailId}
            onClick={() => setDetails((value) => !value)}
            className="text-xs text-ink-muted underline-offset-2 hover:text-ink hover:underline"
          >
            {details ? t("ask.decision.hideDetails") : t("ask.decision.details")}
          </button>
        )}
        <button
          type="button"
          disabled={disabled}
          onClick={() => onPrepare(key)}
          className="inline-flex h-7 shrink-0 items-center rounded border border-line-strong px-2.5 text-xs font-medium text-ink hover:bg-surface-muted disabled:opacity-40 pointer-coarse:min-h-11"
        >
          {t("ask.decision.prepare")}
        </button>
      </div>
      {plain.detail && details && (
        <pre id={detailId} className="mt-2 max-h-32 overflow-auto rounded bg-surface-sunken p-2 font-mono text-[11px] whitespace-pre-wrap text-ink-muted" data-verbatim>
          {plain.detail}
        </pre>
      )}
    </li>
  );
}
