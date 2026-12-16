// SPDX-License-Identifier: Apache-2.0
"use client";

import { SidePanel } from "@/components/side-panel";
import { useMessages } from "@/lib/i18n";
import { titleOf } from "./artifact-cards";
import { ArtifactViewer, type ViewedArtifact } from "./artifact-viewer";

/** Wide enough for a slide to be read, narrow enough to leave the discussion its column on a laptop. */
const WIDTH = 560;

/**
 * An artifact in the console's non-modal panel (S95-03, ADR 0295 §4): beside the discussion that wrote it, where
 * the person keeps talking to the assistant while it stays in view, and beside the list of the Artifacts page
 * (S95-04). What it shows is `ArtifactViewer`: the versions, the preview, the source, the downloads, the keeping.
 */
export function ArtifactPanel({
  artifact,
  version,
  latest,
  asked,
  onSelect,
  onClose,
}: {
  artifact: ViewedArtifact;
  /** The version in view. */
  version: number;
  /** The newest version the caller knows: when it moves, the versions are read again. */
  latest: number;
  /** The person opened it, rather than an answer that has just written it. */
  asked: boolean;
  onSelect: (next: { id: string; version: number }) => void;
  onClose: () => void;
}) {
  const { t } = useMessages();
  return (
    <SidePanel open onClose={onClose} label={t("ask.artifactPanel", { name: titleOf(artifact) })} defaultWidth={WIDTH} takeFocus={asked}>
      <ArtifactViewer artifact={artifact} version={version} latest={latest} onSelect={onSelect} />
    </SidePanel>
  );
}
