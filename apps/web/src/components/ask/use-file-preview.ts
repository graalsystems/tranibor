// SPDX-License-Identifier: Apache-2.0
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Conversation, ConversationFile } from "@/lib/assistants-api";

/** From this width the panel sits beside the discussion; under it, it covers it and opens only when asked. */
const BESIDE = "(min-width: 1024px)";

/** Every file the answers of the discussion wrote, oldest first. */
export function writtenFiles(conversation: Conversation | undefined): ConversationFile[] {
  const byId = new Map((conversation?.messages ?? []).flatMap((m) => m.files ?? []).map((f) => [f.id, f]));
  return [...byId.values()];
}

/**
 * Which file the panel shows (ADR 0293): the one the person opens, or the one an answer has just written while
 * this page was open, on a screen that has the room. A discussion opened again starts with the panel closed. A
 * file erased since closes it.
 */
export function useFilePreview(conversation: Conversation | undefined) {
  const files = useMemo(() => writtenFiles(conversation), [conversation]);
  const [shown, setShown] = useState<{ id: string; asked: boolean } | null>(null);
  const known = useRef<{ discussion: string; ids: Set<string> } | null>(null);
  useEffect(() => {
    if (!conversation) return;
    const before = known.current;
    known.current = { discussion: conversation.id, ids: new Set(files.map((f) => f.id)) };
    if (before?.discussion !== conversation.id) return;
    const fresh = files.filter((f) => !before.ids.has(f.id)).at(-1);
    if (fresh && window.matchMedia?.(BESIDE).matches) setShown({ id: fresh.id, asked: false });
  }, [conversation, files]);
  const file = files.find((f) => f.id === shown?.id) ?? null;
  return {
    file,
    /** The revisions of the open file: the files of the same name, oldest first. */
    versions: file ? files.filter((f) => f.filename === file.filename) : [],
    /** True when the person opened it: the panel then takes the focus. */
    asked: shown?.asked ?? false,
    show: useCallback((next: ConversationFile) => setShown({ id: next.id, asked: true }), []),
    close: useCallback(() => setShown(null), []),
  };
}
