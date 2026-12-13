// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import type { CSSProperties } from "react";
import { FileViewer, useObjectUrl } from "@/components/file-viewer";
import { SidePanel } from "@/components/side-panel";
import { Empty, ErrorNote, Select } from "@/components/ui";
import { humanSize } from "@/lib/artifacts";
import { assistantsApi, type ConversationFile } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { shownOf } from "./file-cards";

/** Wide enough for a slide to be read, narrow enough to leave the discussion its column on a laptop. */
const WIDTH = 560;
/** The viewers scroll on their own in a ticket; here the panel is the scroller. */
const UNBOUNDED = { "--viewer-height": "none" } as CSSProperties;

/**
 * The preview beside the discussion (ADR 0293): the file an answer wrote, its earlier versions (the files of the
 * same name), and its download. The same non-modal panel and the same viewers as the rest of the console: the
 * person keeps talking to the assistant while the file stays in view.
 */
export function FilePanel({
  conversation,
  file,
  versions,
  asked,
  onSelect,
  onClose,
}: {
  conversation: string;
  file: ConversationFile;
  versions: readonly ConversationFile[];
  /** The person opened it, rather than an answer that has just written it. */
  asked: boolean;
  onSelect: (file: ConversationFile) => void;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const content = useQuery({
    queryKey: ["conversation-file-content", conversation, file.id],
    queryFn: () => assistantsApi.conversationFileContent(conversation, file.id),
    // A file never changes under its id: another version is another file.
    staleTime: Infinity,
    retry: false,
  });
  const url = useObjectUrl(content.data);
  const shown = shownOf(file, content.data?.type);
  return (
    <SidePanel open onClose={onClose} label={t("ask.filePanel", { name: file.filename })} defaultWidth={WIDTH} takeFocus={asked}>
      <div className="space-y-3 p-4" data-file-preview={file.id} style={UNBOUNDED}>
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <span>{humanSize(file.size)}</span>
          {versions.length > 1 && (
            <Select
              aria-label={t("ask.fileVersion")}
              value={file.id}
              onChange={(event) => onSelect(versions.find((v) => v.id === event.target.value) ?? file)}
              className="w-auto"
            >
              {versions.map((v, index) => (
                <option key={v.id} value={v.id}>
                  {t("ask.fileVersionN", { n: index + 1, total: versions.length })}
                </option>
              ))}
            </Select>
          )}
          {url && (
            <a href={url} download={file.filename} className="ml-auto inline-flex items-center gap-1.5 text-accent-strong">
              <Download size={14} aria-hidden />
              {t("ask.download")}
            </a>
          )}
        </div>
        {content.error ? (
          <ErrorNote>{t("ask.fileUnavailable", { reason: (content.error as Error).message })}</ErrorNote>
        ) : !content.data ? (
          <Empty>{t("ask.fileLoading")}</Empty>
        ) : (
          <FileViewer key={file.id} file={shown} blob={content.data} url={url} />
        )}
      </div>
    </SidePanel>
  );
}
