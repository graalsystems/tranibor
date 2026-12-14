// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { AttachmentsField } from "@/components/workflows/attachments-field";
import { Button, Empty, ErrorNote } from "@/components/ui";
import { api, artifactDownloadUrl } from "@/lib/api";
import { humanSize } from "@/lib/artifacts";
import { type AttachmentRule, handedFiles } from "@/lib/attachments";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { Artifact } from "@/lib/types";

/** Who handed a file, in words (ADR 0201 §2). */
function handedBy(artifact: Artifact, t: Translate): string {
  return artifact.handed_by === "a2a"
    ? t("workflow.files.anApplication")
    : t("workflow.files.aPerson");
}

/**
 * The files handed to a work item (ADR 0201): name, type, size, who handed each and when, a download
 * through the content route, and "Add files" while the work item is not terminal.
 */
export function FilesCard({
  itemId,
  artifacts,
  rule,
  terminal,
  onChanged,
}: {
  itemId: string;
  artifacts: Artifact[];
  /** What the workflow accepts; null when it declares nothing (files an application sent are still listed). */
  rule: AttachmentRule | null;
  terminal: boolean;
  onChanged: () => void;
}) {
  const { t } = useMessages();
  const files = handedFiles(artifacts);
  const [adding, setAdding] = useState(false);
  const [chosen, setChosen] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const open = !terminal && rule !== null;

  async function send() {
    setBusy(true);
    setError(null);
    try {
      await api.attachWorkItemFiles(itemId, chosen);
      setChosen([]);
      setAdding(false);
      onChanged();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("workflow.files.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 text-sm" data-testid="files-card">
      {files.length === 0 ? (
        <Empty>{t("workflow.files.none")}</Empty>
      ) : (
        <ul className="divide-y divide-line" data-testid="handed-files">
          {files.map((file) => (
            <li
              key={file.name}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2"
            >
              <a
                className="break-all font-mono text-primary-text underline"
                href={artifactDownloadUrl(
                  itemId,
                  `${file.name}@${file.version}`,
                )}
                download
                data-verbatim
              >
                {file.name}
              </a>
              <span className="text-xs text-ink-muted">
                {file.type} · {humanSize(file.size)} ·{" "}
                {t("workflow.files.handedBy", { who: handedBy(file, t) })}
                {file.created_at ? ` · ${shortDate(file.created_at)}` : ""}
                {file.version > 1
                  ? ` · ${t("workflow.files.revision", { version: file.version })}`
                  : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      {open &&
        (adding ? (
          <div className="space-y-2">
            <AttachmentsField
              rule={rule}
              files={chosen}
              onChange={setChosen}
              disabled={busy}
            />
            <div className="flex gap-2">
              <Button
                tone="primary"
                size="sm"
                disabled={busy || chosen.length === 0}
                onClick={() => void send()}
              >
                {t("workflow.files.send")}
              </Button>
              <Button
                size="sm"
                disabled={busy}
                onClick={() => {
                  setAdding(false);
                  setChosen([]);
                  setError(null);
                }}
              >
                {t("workflow.files.cancel")}
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" onClick={() => setAdding(true)}>
            {t("workflow.files.add")}
          </Button>
        ))}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
