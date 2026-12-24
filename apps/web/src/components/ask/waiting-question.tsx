// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useRef, useState } from "react";
import { useMessages } from "@/lib/i18n";
import { keepUnsent, unsent } from "@/lib/unsent";
import type { ComposerSendOptions } from "./composer";
import type { useComposerFiles } from "./use-composer-files";

/** A question written during an answer (ADR 0361 §7): what goes with it, kept until the answer ends. */
export interface Waiting {
  text: string;
  options?: ComposerSendOptions;
  files: ReturnType<ReturnType<typeof useComposerFiles>["take"]>;
}

/** Why the waiting place says something else than "Waiting": a second question, or one given back. */
export type WaitingNote = "already" | "back";

/**
 * The one waiting place of a box. It is in memory; its text is also held for the tab, so that leaving the page
 * does not lose it: it then comes back through `restore`, as a draft, and is never sent by itself.
 */
export function useWaitingQuestion(kept: string | undefined, restore: (text: string) => void) {
  const key = kept ? `${kept}.waiting` : null;
  const held = useRef<Waiting | null>(null);
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const [note, setNote] = useState<WaitingNote | null>(null);
  const back = useRef(restore);
  useEffect(() => {
    back.current = restore;
  });
  useEffect(() => {
    const left = key && !held.current ? unsent(key) : "";
    if (!key || !left) return;
    keepUnsent(key, "");
    back.current(left);
  }, [key]);

  function hold(item: Waiting | null) {
    held.current = item;
    setWaiting(item);
    if (key) keepUnsent(key, item?.text ?? "");
  }

  return {
    waiting,
    note,
    setNote,
    /** False when one already waits: the box keeps its text and says why. */
    queue(item: Waiting): boolean {
      setNote(held.current ? "already" : null);
      if (held.current) return false;
      hold(item);
      return true;
    },
    /** Empties the place: whoever takes the question is the only one to have it, so it is sent once. */
    take(): Waiting | null {
      const item = held.current;
      if (item) {
        hold(null);
        setNote(null);
      }
      return item;
    },
  };
}

const button = "h-8 rounded px-2 font-medium text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:h-10";

/** The waiting place, just above the box. */
export function WaitingQuestion({
  waiting,
  note,
  onCancel,
  onEdit,
}: {
  waiting: Waiting | null;
  note: WaitingNote | null;
  onCancel: () => void;
  onEdit: () => void;
}) {
  const { t } = useMessages();
  return (
    // Always there: a live region must exist before what it announces.
    <div aria-live="polite" data-testid="waiting-question">
      {(waiting || note) && (
        <div className="rounded-md border border-line bg-raised px-3 py-2 text-xs text-ink-muted shadow-raised">
          {waiting && (
            <>
              <div className="flex flex-wrap items-center gap-x-2">
                <span className="flex-1">{t("ask.queued")}</span>
                <button type="button" className={button} onClick={onCancel}>
                  {t("ask.editCancel")}
                </button>
                <button type="button" className={button} onClick={onEdit}>
                  {t("ask.edit")}
                </button>
              </div>
              <p className="line-clamp-2 break-words whitespace-pre-wrap text-sm text-ink">{waiting.text}</p>
            </>
          )}
          {note && <p>{t(note === "already" ? "ask.queued.already" : "ask.queued.back")}</p>}
        </div>
      )}
    </div>
  );
}
