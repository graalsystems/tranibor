// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { assistantsApi } from "@/lib/assistants-api";
import { fileErrorOf, namedPaste, refusalAtDrop } from "@/lib/discussion-files";
import { useMessages } from "@/lib/i18n";
import { previewOf } from "./discussion-images";
import type { BoxChip, FileSource } from "./use-composer-files";

let counter = 0;

/**
 * The files given on the Ask home, where there is no discussion yet (S63-90): refused at the drop like a
 * discussion's, `held` in the browser until the message goes, then uploaded to the discussion just opened.
 */
export function usePendingFiles(): FileSource & { upload: (conversation: string) => Promise<BoxChip[] | null> } {
  const { t } = useMessages();
  const client = useQueryClient();
  const [chips, setChips] = useState<BoxChip[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  // The discussion the files went to, so that one taken back afterwards leaves it too.
  const sentTo = useRef<string | null>(null);

  const patch = (key: string, change: Partial<BoxChip>) => setChips((all) => all.map((f) => (f.key === key ? { ...f, ...change } : f)));

  function add(given: File[]) {
    const refused: string[] = [];
    const accepted: BoxChip[] = [];
    // A pasted screenshot comes as `image.png`, or with no name: it gets one that says when (S63-93).
    for (const file of given.map((f) => namedPaste(f))) {
      const why = refusalAtDrop(file, chips.length + accepted.length);
      if (why) refused.push(t(why.key, why.values));
      else accepted.push({ key: `s${++counter}`, file, state: "held", preview: previewOf(file) });
    }
    setNotes(refused);
    if (accepted.length > 0) setChips((all) => [...all, ...accepted]);
  }

  function remove(chip: BoxChip) {
    setChips((all) => all.filter((f) => f.key !== chip.key));
    if (chip.preview) URL.revokeObjectURL(chip.preview);
    if (chip.id && sentTo.current) void assistantsApi.deleteConversationFile(sentTo.current, chip.id).catch(() => undefined);
  }

  /** Uploads what is not on the server yet; the files once there, or null when one did not make it. */
  async function upload(id: string): Promise<BoxChip[] | null> {
    sentTo.current = id;
    const done = await Promise.all(
      chips.map(async (chip): Promise<BoxChip> => {
        if (chip.state === "ready" && chip.id) return chip;
        // Only an upload that did not go through is tried again: a file the API could not read or refused stays so.
        if (chip.state === "failed" && chip.error && chip.error !== "upload") return chip;
        patch(chip.key, { state: "uploading", error: undefined });
        try {
          const stored = await assistantsApi.uploadConversationFile(id, chip.file, () => patch(chip.key, { state: "reading" }));
          const next: BoxChip = { ...chip, state: stored.state, id: stored.id, error: stored.state === "failed" ? "read" : undefined };
          patch(chip.key, next);
          return next;
        } catch (cause) {
          const next: BoxChip = { ...chip, state: "failed", error: fileErrorOf(cause) };
          patch(chip.key, next);
          return next;
        }
      }),
    );
    if (done.length > 0) void client.invalidateQueries({ queryKey: ["conversation-files", id] });
    return done.every((f) => f.state === "ready" && f.id) ? done : null;
  }

  return { chips, notes, add, remove, upload };
}
