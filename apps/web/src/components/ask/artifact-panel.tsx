// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState, type CSSProperties } from "react";
import { FileViewer, useObjectUrl } from "@/components/file-viewer";
import { SidePanel } from "@/components/side-panel";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { assistantsApi, type ExportFormat, type MessageArtifact } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { formatOf, formatsOf, shownOf, titleOf } from "./artifact-cards";

/** Wide enough for a slide to be read, narrow enough to leave the discussion its column on a laptop. */
const WIDTH = 560;
/** The viewers scroll on their own in a ticket; here the panel is the scroller. */
const UNBOUNDED = { "--viewer-height": "none" } as CSSProperties;

type Tab = "preview" | "source";

/**
 * The preview beside the discussion (S95-03, ADR 0295 §4): an artifact Ask wrote, the versions the SERVER numbered
 * (`GET /artifacts/{id}`), the export of the version in view in the viewers a ticket uses, its Markdown source in
 * a second tab, and its downloads. The same non-modal panel as the rest of the console: the person keeps talking
 * to the assistant while the artifact stays in view.
 */
export function ArtifactPanel({
  artifact,
  version,
  latest,
  asked,
  onSelect,
  onClose,
}: {
  artifact: MessageArtifact;
  /** The version in view. */
  version: number;
  /** The newest version the discussion's answers name: when it moves, the versions are read again. */
  latest: number;
  /** The person opened it, rather than an answer that has just written it. */
  asked: boolean;
  onSelect: (next: { id: string; version: number }) => void;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const [tab, setTab] = useState<Tab>("preview");
  const name = titleOf(artifact);
  const head = useQuery({
    queryKey: ["artifact", artifact.id, latest],
    queryFn: () => assistantsApi.artifact(artifact.id),
    retry: false,
  });
  const format: ExportFormat = tab === "source" ? "md" : formatOf(artifact);
  const content = useQuery({
    queryKey: ["artifact-export", artifact.id, version, format],
    queryFn: () => assistantsApi.artifactExport(artifact.id, version, format),
    // A version never changes: another content is another version.
    staleTime: Infinity,
    retry: false,
  });
  const url = useObjectUrl(content.data);
  // Newest first, as the server lists them; until it answers, the version in view is the one known.
  const versions = head.data?.versions.items.map((v) => v.version) ?? [version];
  // Said of the version in view, by the server (S95-05, ADR 0295 §10): an earlier version may not be.
  const restricted = head.data?.versions.items.some((v) => v.version === version && v.restricted === true) ?? false;
  const tabs: readonly Tab[] = ["preview", "source"];
  return (
    <SidePanel open onClose={onClose} label={t("ask.artifactPanel", { name })} defaultWidth={WIDTH} takeFocus={asked}>
      <div className="space-y-3 p-4" data-artifact-preview={artifact.id} style={UNBOUNDED}>
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <Select
            aria-label={t("ask.artifactVersion")}
            value={String(version)}
            onChange={(event) => onSelect({ id: artifact.id, version: Number(event.target.value) })}
            className="w-auto"
          >
            {versions.map((n) => (
              <option key={n} value={n}>
                {t(n === versions[0] && head.data ? "ask.artifactVersionLatest" : "ask.artifactVersionN", { n })}
              </option>
            ))}
          </Select>
          {restricted && (
            <Badge tone="warn" title={t("ask.artifactRestrictedWhy")}>
              {t("ask.artifactRestricted")}
            </Badge>
          )}
          <span className="ml-auto inline-flex flex-wrap items-center gap-x-3 gap-y-1">
            <Download size={14} aria-hidden />
            {formatsOf(artifact).map((f) => (
              <a
                key={f}
                href={assistantsApi.artifactExportUrl(artifact.id, version, f)}
                download={`${name}.${f}`}
                aria-label={t("ask.artifactDownload", { name, format: f.toUpperCase() })}
                className="text-primary-text"
              >
                {f.toUpperCase()}
              </a>
            ))}
          </span>
        </div>
        <div role="tablist" aria-label={t("ask.artifactTabs")} className="flex gap-1 border-b border-line">
          {tabs.map((each) => (
            <button
              key={each}
              type="button"
              role="tab"
              id={`artifact-tab-${each}`}
              aria-selected={each === tab}
              aria-controls="artifact-tabpanel"
              onClick={() => setTab(each)}
              className={"inline-flex min-h-9 items-center px-3 text-xs " + (each === tab ? "border-b-2 border-primary text-ink" : "text-ink-muted hover:text-ink")}
            >
              {t(`ask.artifactTab.${each}`)}
            </button>
          ))}
        </div>
        <div role="tabpanel" id="artifact-tabpanel" aria-labelledby={`artifact-tab-${tab}`}>
          {head.error || content.error ? (
            <ErrorNote>{t("ask.artifactUnavailable", { reason: ((head.error ?? content.error) as Error).message })}</ErrorNote>
          ) : !content.data ? (
            <Empty>{t("ask.artifactLoading")}</Empty>
          ) : (
            <FileViewer key={`${artifact.id}@${version}.${format}`} file={shownOf(artifact, format, content.data.type)} blob={content.data} url={url} />
          )}
        </div>
      </div>
    </SidePanel>
  );
}
