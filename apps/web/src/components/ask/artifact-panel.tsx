// SPDX-License-Identifier: Apache-2.0
"use client";

import { SidePanel } from "@/components/side-panel";
import { useMessages } from "@/lib/i18n";
import { titleOf } from "./artifact-cards";
import { ArtifactViewer, type ViewedArtifact } from "./artifact-viewer";

/** Wide enough for a slide to be read, narrow enough to leave most of the page in sight on a laptop. */
const WIDTH = 560;

/**
 * An artifact in the console's non-modal side panel (S95-03, ADR 0293 §10, ADR 0295 §4): over the discussion that
 * wrote it and over the list of the Artifacts page (S95-04). As amended by S91-36 (product owner, 2026-12-22) it
 * lies over the page instead of making room beside it, and a press anywhere else closes it. What it shows is
 * `ArtifactViewer`: the versions, the preview, the source, the downloads, the keeping. Its controls change the view or
 * act at once (keep, share), so it holds no unsaved input: `dirty={false}`, and a press elsewhere always closes it.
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
    <SidePanel open onClose={onClose} title={t("ask.artifactPanel", { name: titleOf(artifact) })} defaultWidth={WIDTH} takeFocus={asked} testId="artifact-panel" dirty={false}>
      <ArtifactViewer artifact={artifact} version={version} latest={latest} onSelect={onSelect} />
    </SidePanel>
  );
}
