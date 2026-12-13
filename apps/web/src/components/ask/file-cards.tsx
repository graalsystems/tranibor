// SPDX-License-Identifier: Apache-2.0
"use client";

import { Download } from "lucide-react";
import { iconOf, type Shown } from "@/components/file-viewer";
import { humanSize } from "@/lib/artifacts";
import { assistantsApi, type ConversationFile } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { extensionOf } from "@/lib/discussion-files";
import { useMessages } from "@/lib/i18n";

/** The formats Ask writes (`documents/render.py`, `EXTENSIONS`), by extension. */
const TYPES: Record<string, Shown["type"]> = { pptx: "pptx", docx: "docx", xlsx: "xlsx", md: "markdown" };

/** A file of a discussion as the shared viewer reads one: its type is its extension. */
export function shownOf(file: ConversationFile, mediaType = ""): Shown {
  return { name: file.filename, type: TYPES[extensionOf(file.filename)] ?? "file", kind: "file", media_type: mediaType };
}

/**
 * The files an answer wrote (ADR 0293), one card each: what it is, a click that previews it beside the
 * discussion, and a download that needs no preview.
 */
export function FileCards({
  conversation,
  files,
  onOpen,
  open,
}: {
  conversation: string;
  files: readonly ConversationFile[];
  onOpen?: (file: ConversationFile) => void;
  open?: string | null;
}) {
  const { t } = useMessages();
  if (files.length === 0) return null;
  return (
    <ul className="space-y-2" aria-label={t("ask.files")} data-testid="file-cards">
      {files.map((file) => {
        const Icon = iconOf(shownOf(file));
        const body = (
          <>
            <span aria-hidden className="inline-flex size-9 shrink-0 items-center justify-center rounded bg-surface-muted text-ink-muted">
              <Icon size={18} strokeWidth={1.75} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium text-ink" data-verbatim>
                {file.filename}
              </span>
              <span className="block text-xs text-ink-muted">
                {extensionOf(file.filename).toUpperCase()} · {humanSize(file.size)}
              </span>
            </span>
          </>
        );
        return (
          <li
            key={file.id}
            className={cn(
              "flex max-w-md items-center gap-1 rounded-md border bg-surface pr-1",
              file.id === open ? "border-accent-line" : "border-line",
            )}
          >
            {onOpen ? (
              <button
                type="button"
                onClick={() => onOpen(file)}
                aria-label={t(file.id === open ? "ask.filePreviewed" : "ask.filePreview", { name: file.filename })}
                className="flex min-w-0 flex-1 items-center gap-3 rounded-md p-2 text-left hover:bg-surface-muted"
              >
                {body}
              </button>
            ) : (
              <div className="flex min-w-0 flex-1 items-center gap-3 p-2">{body}</div>
            )}
            <a
              href={assistantsApi.conversationImageUrl(conversation, file.id)}
              download={file.filename}
              aria-label={t("ask.fileDownload", { name: file.filename })}
              title={t("ask.fileDownload", { name: file.filename })}
              className="inline-flex size-9 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:size-11"
            >
              <Download size={16} aria-hidden />
            </a>
          </li>
        );
      })}
    </ul>
  );
}
