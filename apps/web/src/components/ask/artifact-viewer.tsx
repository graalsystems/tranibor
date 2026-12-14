// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, BookmarkCheck, Download } from "lucide-react";
import { useId, useState, type CSSProperties } from "react";
import { FileViewer, useObjectUrl, type Shown } from "@/components/file-viewer";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ArtifactHead, type ArtifactHeadDetail, type ExportFormat, type MessageArtifact } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { formatOf, formatsOf, shownOf, titleOf } from "./artifact-cards";

/** The viewers scroll on their own in a ticket; here whatever holds the viewer is the scroller. */
const UNBOUNDED = { "--viewer-height": "none" } as CSSProperties;

type Tab = "preview" | "source";

/** What the viewer needs to know of an artifact before the server answers: an answer's card or a row of a list. */
export type ViewedArtifact = Pick<MessageArtifact, "id" | "name" | "title" | "layout"> & {
  /** The type of its latest revision, when the caller knows it: anything but Markdown is a file, served as it is. */
  type?: string | null;
};

/** The key the artifact's head is read under: `latest` moves when a new version is written, and it is read again. */
export const artifactKey = (id: string, latest: number) => ["artifact", id, latest] as const;
/** Every list of the person's artifacts is read under a key that starts with this one. */
export const MY_ARTIFACTS_KEY = ["my-artifacts"] as const;

/**
 * An artifact a person holds, read (S95-03 and S95-04, ADR 0295 §4 and §6): the versions the SERVER numbered
 * (`GET /artifacts/{id}`), the export of the version in view in the viewers a ticket uses, its Markdown source in a
 * second tab, its downloads, and whether the person keeps it. It is the content of the panel beside a discussion
 * and of the one the Artifacts page opens: one viewer, wherever an artifact is read.
 */
export function ArtifactViewer({
  artifact,
  version,
  latest,
  onSelect,
}: {
  artifact: ViewedArtifact;
  /** The version in view. */
  version: number;
  /** The newest version the caller knows: when it moves, the versions are read again. */
  latest: number;
  onSelect: (next: { id: string; version: number }) => void;
}) {
  const { t } = useMessages();
  const [tab, setTab] = useState<Tab>("preview");
  const name = titleOf(artifact);
  const head = useQuery({
    queryKey: artifactKey(artifact.id, latest),
    queryFn: () => assistantsApi.artifact(artifact.id),
    retry: false,
  });
  const revision = head.data?.versions.items.find((v) => v.version === version);
  // Ask writes Markdown, and an Office file is its export; a revision that is a file is served as it was written.
  const markdown = (revision?.type ?? artifact.type ?? "markdown") === "markdown";
  const format: ExportFormat = tab === "source" ? "md" : formatOf(artifact);
  const content = useQuery({
    queryKey: markdown ? ["artifact-export", artifact.id, version, format] : ["artifact-content", artifact.id, version],
    queryFn: () => (markdown ? assistantsApi.artifactExport(artifact.id, version, format) : assistantsApi.artifactContent(artifact.id, version)),
    // A version never changes: another content is another version.
    staleTime: Infinity,
    retry: false,
  });
  const url = useObjectUrl(content.data);
  // Newest first, as the server lists them; until it answers, the version in view is the one known.
  const versions = head.data?.versions.items.map((v) => v.version) ?? [version];
  // Said of the version in view, by the server (S95-05, ADR 0295 §10): an earlier version may not be.
  const restricted = revision?.restricted === true;
  const tabs: readonly Tab[] = ["preview", "source"];
  const file: Shown = markdown
    ? shownOf(artifact, format, content.data?.type)
    : { name, type: revision?.type ?? "file", kind: revision?.kind ?? "file", media_type: revision?.media_type ?? content.data?.type ?? "" };
  const shown =
    head.error || content.error ? (
      <ErrorNote>{t("ask.artifactUnavailable", { reason: ((head.error ?? content.error) as Error).message })}</ErrorNote>
    ) : !content.data ? (
      <Empty>{t("ask.artifactLoading")}</Empty>
    ) : (
      <FileViewer key={`${artifact.id}@${version}.${markdown ? format : file.type}`} file={file} blob={content.data} url={url} />
    );
  return (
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
          {markdown ? (
            formatsOf(artifact).map((f) => (
              <a
                key={f}
                href={assistantsApi.artifactExportUrl(artifact.id, version, f)}
                download={`${name}.${f}`}
                aria-label={t("ask.artifactDownload", { name, format: f.toUpperCase() })}
                className="text-primary-text"
              >
                {f.toUpperCase()}
              </a>
            ))
          ) : (
            <a href={assistantsApi.artifactContentUrl(artifact.id, version)} download className="text-primary-text">
              {t("ask.artifactDownloadFile", { name })}
            </a>
          )}
        </span>
      </div>
      <KeepToggle id={artifact.id} latest={latest} head={head.data} />
      {markdown ? (
        <>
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
            {shown}
          </div>
        </>
      ) : (
        shown
      )}
    </div>
  );
}

/**
 * Whether the person keeps the artifact (S95-04, ADR 0295 §6), and the gesture that changes it: kept, it stays
 * after its discussion is erased. The server answers before the state shown moves. Stopping to keep an artifact
 * whose discussion is gone is refused (409): it would belong to nothing, so the person is told to erase it.
 */
function KeepToggle({ id, latest, head }: { id: string; latest: number; head: ArtifactHeadDetail | undefined }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const hint = useId();
  const kept = head?.kept === true;
  const change = useMutation({
    mutationFn: (keep: boolean): Promise<ArtifactHead> => (keep ? assistantsApi.keepArtifact(id) : assistantsApi.unkeepArtifact(id)),
    onSuccess: (now) => {
      // The answer is the head: what it says of the keeping joins the versions already read.
      client.setQueryData<ArtifactHeadDetail>(artifactKey(id, latest), (before) => (before ? { ...before, kept: now.kept, kept_at: now.kept_at } : before));
      return client.invalidateQueries({ queryKey: MY_ARTIFACTS_KEY });
    },
  });
  const Icon = kept ? BookmarkCheck : Bookmark;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
        <button
          type="button"
          aria-pressed={kept}
          aria-describedby={hint}
          disabled={!head || change.isPending}
          onClick={() => change.mutate(!kept)}
          className={cn(
            "inline-flex h-7 shrink-0 items-center gap-1.5 rounded border px-2.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-40 pointer-coarse:min-h-11",
            kept ? "border-primary-line bg-primary-subtle text-primary-text" : "border-line-strong bg-raised text-ink hover:bg-surface-muted",
          )}
        >
          <Icon size={14} aria-hidden />
          {t("ask.artifactKeep")}
        </button>
        <span id={hint} className="min-w-0 flex-1">
          {t(kept ? "ask.artifactKeptHint" : "ask.artifactKeepHint")}
        </span>
      </div>
      {change.error && (
        <ErrorNote>
          {change.error instanceof ApiError && change.error.status === 409
            ? t("ask.artifactUnkeepRefused")
            : t("ask.artifactKeepFailed", { reason: change.error.message })}
        </ErrorNote>
      )}
    </div>
  );
}
