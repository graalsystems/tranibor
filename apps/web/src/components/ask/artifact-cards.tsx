// SPDX-License-Identifier: Apache-2.0
"use client";

import { Download } from "lucide-react";
import { iconOf, type Shown } from "@/components/file-viewer";
import { keepsSidePanel } from "@/components/side-panel";
import { assistantsApi, type ExportFormat, type MessageArtifact } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { PAGE_EXTENSION, type PageType } from "@/lib/pages";

type Layout = NonNullable<MessageArtifact["layout"]>;

/** The file a layout is previewed and downloaded as by default (`artifact_exports.DEFAULT_FORMAT`). */
const DEFAULT_FORMAT: Record<Layout, ExportFormat> = { slides: "pptx", document: "docx", sheet: "xlsx", page: "md", diagram: "md" };
/** The files a layout is offered as: its own first. A workbook holds tables only, so it is a sheet's alone. */
const FORMATS: Record<Layout, readonly ExportFormat[]> = {
  slides: ["pptx", "docx", "md"],
  document: ["docx", "pptx", "md"],
  sheet: ["xlsx", "md"],
  page: ["md"],
  diagram: ["md"],
};
/** The layouts that are a file of their own rather than Markdown (S95-15, ADR 0301): its type. */
const FILES: Partial<Record<Layout, PageType>> = { page: "html", diagram: "mermaid" };

export const layoutOf = (artifact: Pick<MessageArtifact, "layout">): Layout => artifact.layout ?? "document";
export const formatOf = (artifact: Pick<MessageArtifact, "layout">): ExportFormat => DEFAULT_FORMAT[layoutOf(artifact)];
export const formatsOf = (artifact: Pick<MessageArtifact, "layout">): readonly ExportFormat[] => FORMATS[layoutOf(artifact)];
/** The type its content is written in, when the layout says it: what a version is until the server answers. */
export const typeOf = (artifact: Pick<MessageArtifact, "layout">): string => FILES[layoutOf(artifact)] ?? "markdown";
export const titleOf = (artifact: Pick<MessageArtifact, "title" | "name">): string => artifact.title || artifact.name;

/** An export as the shared viewer reads a file: its type is the format asked for. */
export function shownOf(artifact: Pick<MessageArtifact, "title" | "name">, format: ExportFormat, mediaType = ""): Shown {
  const type = format === "md" ? "markdown" : format;
  return { name: `${titleOf(artifact)}.${format}`, type, kind: format === "md" ? "markdown" : "file", media_type: mediaType };
}

/**
 * The artifacts an answer wrote (S95-03, ADR 0295 §5), one card each, at the version that answer wrote: what it
 * is, a click that previews it beside the discussion, and a download that needs no preview.
 */
export function ArtifactCards({
  artifacts,
  onOpen,
  open,
}: {
  artifacts: readonly MessageArtifact[];
  onOpen?: (artifact: MessageArtifact) => void;
  /** The artifact and the version previewed now. */
  open?: { id: string; version: number } | null;
}) {
  const { t } = useMessages();
  if (artifacts.length === 0) return null;
  return (
    <ul className="space-y-2" aria-label={t("ask.artifacts")} data-testid="artifact-cards">
      {artifacts.map((artifact) => {
        // A page or a diagram has one export, its source, named after what it is.
        const page = FILES[layoutOf(artifact)];
        const format = page ? PAGE_EXTENSION[page] : formatOf(artifact);
        const shown = shownOf(artifact, formatOf(artifact));
        const Icon = iconOf(page ? { ...shown, type: page } : shown);
        const name = titleOf(artifact);
        const previewed = open?.id === artifact.id && open.version === artifact.version;
        const body = (
          <>
            <span aria-hidden className="inline-flex size-9 shrink-0 items-center justify-center rounded bg-surface-muted text-ink-muted">
              <Icon size={18} strokeWidth={1.75} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium text-ink" data-verbatim>
                {name}
              </span>
              <span className="block text-xs text-ink-muted">
                {t("ask.artifactMeta", { layout: t(`ask.artifactLayout.${layoutOf(artifact)}`), n: artifact.version })}
              </span>
            </span>
          </>
        );
        return (
          <li
            key={`${artifact.id}@${artifact.version}`}
            className={cn("flex max-w-md items-center gap-1 rounded-md border bg-surface pr-1", previewed ? "border-primary-line" : "border-line")}
          >
            {onOpen ? (
              // It opens or switches the preview by itself: pressing it does not close an open one first.
              <button
                type="button"
                {...keepsSidePanel}
                onClick={() => onOpen(artifact)}
                aria-label={t(previewed ? "ask.artifactPreviewed" : "ask.artifactPreview", { name, n: artifact.version })}
                className="flex min-w-0 flex-1 items-center gap-3 rounded-md p-2 text-left hover:bg-surface-muted"
              >
                {body}
              </button>
            ) : (
              <div className="flex min-w-0 flex-1 items-center gap-3 p-2">{body}</div>
            )}
            <a
              href={assistantsApi.artifactExportUrl(artifact.id, artifact.version)}
              download={`${name}.${format}`}
              aria-label={t("ask.artifactDownload", { name, format: format.toUpperCase() })}
              title={t("ask.artifactDownload", { name, format: format.toUpperCase() })}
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
