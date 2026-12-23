// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { fileRefusal, type AttachmentRule } from "@/lib/attachments";
import { fileErrorOf, isImageName, namedPaste, refusalAtDrop, type FileChip, type FileState } from "@/lib/discussion-files";
import { useMessages } from "@/lib/i18n";
import { previewOf } from "./discussion-images";

/** The ticket a discussion is about, when its workflow takes files from a person and it is still open (ADR 0201). */
export interface TicketTarget {
  id: string;
  label: string;
  rule: AttachmentRule;
}

/** A chip of the box: a file of the discussion, or one `held` until there is a discussion to take it. */
export type BoxChip = Omit<FileChip, "state"> & { state: FileState | "held" };

/** What the box draws of its files, wherever they are: in the discussion, or held by the home until it opens one. */
export interface FileSource {
  chips: BoxChip[];
  notes: string[];
  add(files: File[]): void;
  remove(chip: BoxChip): void;
}

let counter = 0;

/**
 * The files of the message being written: refused at the drop before any upload, uploaded one by one with a
 * state each (uploading, reading, ready, failed), taken back by removing the chip, and optionally copied to the
 * ticket the discussion is about once the message is sent (ADR 0237 §7: an explicit option, never a side effect).
 */
export function useComposerFiles(conversation: string | null, ticket: TicketTarget | null) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [chips, setChips] = useState<FileChip[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const [alsoAdd, setAlsoAdd] = useState(false);
  const held = useQuery({ queryKey: ["conversation-files", conversation], queryFn: () => assistantsApi.conversationFiles(conversation ?? ""), enabled: conversation !== null });
  // What the discussion holds: what the server already has, and what is on its way.
  const count = (held.data?.items.length ?? 0) + chips.filter((c) => !c.id).length;

  const patch = useCallback((key: string, change: Partial<FileChip>) => setChips((all) => all.map((c) => (c.key === key ? { ...c, ...change } : c))), []);

  const add = useCallback(
    (given: File[]) => {
      if (conversation === null) return;
      const refused: string[] = [];
      const accepted: FileChip[] = [];
      // A pasted screenshot comes as `image.png`, or with no name: it gets one that says when (S63-93).
      for (const file of given.map((f) => namedPaste(f))) {
        const why = refusalAtDrop(file, count + accepted.length);
        if (why) refused.push(t(why.key, why.values));
        else accepted.push({ key: `f${++counter}`, file, state: "uploading", preview: previewOf(file) });
      }
      setNotes(refused);
      if (accepted.length === 0) return;
      setChips((all) => [...all, ...accepted]);
      for (const chip of accepted) {
        assistantsApi
          .uploadConversationFile(conversation, chip.file, () => patch(chip.key, { state: "reading" }))
          .then((stored) => patch(chip.key, { state: stored.state, id: stored.id, error: stored.state === "failed" ? "read" : undefined }))
          // An image the API refused says why (S63-93b); anything else is the upload that did not go through.
          .catch((cause: unknown) => patch(chip.key, { state: "failed", error: fileErrorOf(cause) }))
          .finally(() => void client.invalidateQueries({ queryKey: ["conversation-files", conversation] }));
      }
    },
    [client, conversation, count, patch, t],
  );

  const remove = useCallback(
    (chip: FileChip) => {
      setChips((all) => all.filter((c) => c.key !== chip.key));
      if (chip.preview) URL.revokeObjectURL(chip.preview);
      if (chip.id && conversation !== null) {
        void assistantsApi
          .deleteConversationFile(conversation, chip.id)
          .catch(() => undefined)
          .finally(() => void client.invalidateQueries({ queryKey: ["conversation-files", conversation] }));
      }
    },
    [client, conversation],
  );

  /** A message the API refused before its turn started gives its files back to the box (S63-93). */
  const restore = useCallback((given: FileChip[]) => {
    setChips((all) => [...given.filter((c) => !all.some((a) => a.key === c.key)), ...all]);
  }, []);

  /** The message leaves the box with its ready files: they are returned, and the settled chips go. */
  const take = () => {
    setChips((all) => all.filter((c) => c.state === "uploading" || c.state === "reading"));
    return chips.filter((c) => c.state === "ready");
  };

  /** The message went with these files: copy them to the ticket if asked. */
  const sent = useCallback(async (ready: FileChip[]) => {
    if (!alsoAdd || !ticket || ready.length === 0) return;
    const skipped: string[] = [];
    const fits = ready.filter((c) => {
      const why = fileRefusal(c.file.name, c.file.size, ticket.rule);
      if (why) skipped.push(t("ask.ticketSkipped", { name: c.file.name, ticket: ticket.label }));
      return !why;
    });
    const result = [...skipped];
    if (fits.length > 0) {
      try {
        await api.attachWorkItemFiles(ticket.id, fits.map((c) => c.file));
        result.push(t("ask.ticketAdded", { n: fits.length, ticket: ticket.label }));
        void client.invalidateQueries({ queryKey: ["artifacts", ticket.id] });
      } catch {
        result.push(t("ask.ticketRefused", { ticket: ticket.label }));
      }
    }
    setNotes(result);
  }, [alsoAdd, client, t, ticket]);

  return {
    chips,
    notes,
    alsoAdd: alsoAdd && ticket !== null,
    setAlsoAdd,
    add,
    remove,
    take,
    sent,
    restore,
    /** Ids of the files the message is about. */
    readyIds: chips.filter((c) => c.state === "ready" && c.id).map((c) => c.id as string),
    /** Ids of the images among them (S63-93): shown with the message while it is on its way. */
    readyImageIds: chips.filter((c) => c.state === "ready" && c.id && isImageName(c.file.name)).map((c) => c.id as string),
    /** True while a file is still on its way: the message waits for it. */
    waiting: chips.some((c) => c.state === "uploading" || c.state === "reading"),
  };
}
