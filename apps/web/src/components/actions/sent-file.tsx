// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { FileViewer, useObjectUrl } from "@/components/file-viewer";
import { Alert, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import { filenameOf, humanSize } from "@/lib/artifacts";
import { useMessages } from "@/lib/i18n";

/** What stands for a file in an action's parameters (ADR 0397, `services/action_files.py`). */
const REFERENCE = /^artifact:([A-Za-z0-9][A-Za-z0-9_.-]{0,127})@([1-9][0-9]{0,8})#(sha256:[0-9a-f]{64})$/;

export type FileReference = { name: string; version: number; digest: string };

export function fileReference(value: string): FileReference | null {
  const [, name, version, digest] = REFERENCE.exec(value) ?? [];
  return name && version && digest ? { name, version: Number(version), digest } : null;
}

/**
 * The file an effect sends, shown to whoever decides: the revision the action names, held against the digest it
 * was proposed with. Another content, or none, is a warning: the platform would refuse the call (ADR 0397).
 */
export function SentFile({ itemId, file }: { itemId: string; file: FileReference }) {
  const { t } = useMessages();
  const ref = `${file.name}@${file.version}`;
  const listed = useQuery({
    queryKey: ["artifacts", itemId],
    queryFn: () => api.artifacts(itemId),
    retry: false,
  });
  const artifact = listed.data?.find(
    (a) => a.name === file.name && a.version === file.version && a.digest === file.digest,
  );
  const content = useQuery({
    queryKey: ["artifact-content", itemId, ref],
    queryFn: () => api.artifactContent(itemId, ref),
    enabled: artifact !== undefined,
    retry: false,
  });
  const url = useObjectUrl(content.data);
  const error = listed.error ?? content.error;
  if (error || (listed.data && !artifact))
    return (
      <Alert tone="danger" title={t("project.action.fileNotShown", { name: ref })}>
        <p>{error ? (error as Error).message : t("project.action.fileNotShownText")}</p>
      </Alert>
    );
  if (!artifact || !content.data) return <Empty>{t("partsA.artifacts.loading")}</Empty>;
  return (
    <div className="space-y-1" data-testid={`sent-file-${file.name}`}>
      <p className="flex flex-wrap items-center gap-x-3 text-xs text-ink-muted">
        <span>{ref}</span>
        <span>{artifact.media_type}</span>
        <span>{humanSize(artifact.size)}</span>
        {url && (
          <a href={url} download={filenameOf(artifact)} className="text-primary-text">
            {t("partsA.artifacts.download", { filename: filenameOf(artifact) })}
          </a>
        )}
      </p>
      <FileViewer file={artifact} blob={content.data} url={url} />
    </div>
  );
}
