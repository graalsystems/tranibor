// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect } from "react";
import { SidePanel } from "@/components/side-panel";
import { useMessages } from "@/lib/i18n";
import { titleOf } from "./artifact-cards";
import { ArtifactViewer, type ViewedArtifact } from "./artifact-viewer";

/** Wide enough for a slide to be read, narrow enough to leave most of the page in sight on a laptop. */
const WIDTH = 560;

/** The room the panel leaves under it for the discussion's box, a CSS length on the panel itself (`globals.css`): the page's
 * own style is never touched. */
export const COMPOSER_ROOM = "--ask-composer-room";

/**
 * Keeps `COMPOSER_ROOM` at the height the discussion's box takes from the bottom of the window, plus a gap, while the
 * panel is open: the panel lies over the discussion but stops above its box, so Send, the model, the effort and the
 * field stay in sight and in reach at every width (measured on 2026-12-22 at 1280 px: a panel down to the bottom covered
 * all four). With no box on the page (the Artifacts page), the room is zero and the panel goes down to the bottom.
 */
function useComposerRoom() {
  useEffect(() => {
    const panel = document.querySelector<HTMLElement>('[data-testid="artifact-panel"]');
    const box = document.querySelector<HTMLElement>('[data-testid="composer"]');
    if (!panel || !box) return;
    const measure = () => {
      const room = Math.max(0, Math.round(window.innerHeight - box.getBoundingClientRect().top));
      panel.style.setProperty(COMPOSER_ROOM, `${room}px`);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(box);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
}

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
  useComposerRoom();
  return (
    <SidePanel
      open
      onClose={onClose}
      title={t("ask.artifactPanel", { name: titleOf(artifact) })}
      defaultWidth={WIDTH}
      takeFocus={asked}
      testId="artifact-panel"
      dirty={false}
      className="ask-over-composer"
    >
      <ArtifactViewer artifact={artifact} version={version} latest={latest} onSelect={onSelect} />
    </SidePanel>
  );
}
