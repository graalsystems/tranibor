// SPDX-License-Identifier: Apache-2.0
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Conversation, MessageArtifact } from "@/lib/assistants-api";

/** From this width the panel sits beside the discussion; under it, it covers it and opens only when asked. */
const BESIDE = "(min-width: 1024px)";

const keyOf = (artifact: Pick<MessageArtifact, "id" | "version">) => `${artifact.id}@${artifact.version}`;

/** Every version the answers of the discussion wrote, oldest first: what the server said, nothing matched here. */
export function writtenArtifacts(conversation: Conversation | undefined): MessageArtifact[] {
  const byKey = new Map((conversation?.messages ?? []).flatMap((m) => m.artifacts ?? []).map((a) => [keyOf(a), a]));
  return [...byKey.values()];
}

/**
 * Which artifact the panel shows, and at which version (S95-03, ADR 0295): the one the person opens, or the one an
 * answer has just written while this page was open, on a screen that has the room. A discussion opened again starts
 * with the panel closed. An artifact erased since (no answer carries it any more) closes it.
 */
export function useArtifactPreview(conversation: Conversation | undefined) {
  const written = useMemo(() => writtenArtifacts(conversation), [conversation]);
  const [shown, setShown] = useState<{ id: string; version: number; asked: boolean } | null>(null);
  const known = useRef<{ discussion: string; keys: Set<string> } | null>(null);
  useEffect(() => {
    if (!conversation) return;
    const before = known.current;
    known.current = { discussion: conversation.id, keys: new Set(written.map(keyOf)) };
    if (before?.discussion !== conversation.id) return;
    const fresh = written.filter((a) => !before.keys.has(keyOf(a))).at(-1);
    if (fresh && window.matchMedia?.(BESIDE).matches) setShown({ id: fresh.id, version: fresh.version, asked: false });
  }, [conversation, written]);
  const ofShown = written.filter((a) => a.id === shown?.id);
  const artifact = ofShown.find((a) => a.version === shown?.version) ?? ofShown.at(-1) ?? null;
  return {
    /** The artifact in the panel, as the answer that wrote the version in view carries it. */
    artifact,
    /** The version in view: the one the person chose in the panel, which may be one no answer of this page names. */
    version: artifact && shown ? shown.version : null,
    /** The newest version the discussion's answers name: the panel reads the versions again when it moves. */
    latest: ofShown.reduce((max, a) => Math.max(max, a.version), 0),
    /** True when the person opened it: the panel then takes the focus. */
    asked: shown?.asked ?? false,
    show: useCallback((next: Pick<MessageArtifact, "id" | "version">) => setShown({ id: next.id, version: next.version, asked: true }), []),
    close: useCallback(() => setShown(null), []),
  };
}
