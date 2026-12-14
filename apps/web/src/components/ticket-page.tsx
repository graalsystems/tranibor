// SPDX-License-Identifier: Apache-2.0
"use client";

import { FileViewer } from "@/components/file-viewer";
import { PageFrame } from "@/components/page-frame";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { isPage } from "@/lib/pages";
import { useSession } from "@/lib/session";
import type { Artifact } from "@/lib/types";

/**
 * A page or a diagram a step left on the ticket (S95-15, ADR 0301 point 10), run in the frame a person's artifact
 * runs in. The server decides from the ticket alone: its restricted mark, and whether anybody handed it a
 * file; then from the organisation's choice, since what a step wrote counts as made from sources.
 */
export function TicketPage({ itemId, artifact, blob }: { itemId: string; artifact: Artifact; blob: Blob }) {
  const { t } = useMessages();
  const { org } = useSession();
  const ref = `${artifact.name}@${artifact.version}`;
  if (!isPage(artifact.type)) return null;
  return (
    <PageFrame
      type={artifact.type}
      name={artifact.name}
      by={t("pages.by.run")}
      org={org}
      pageKey={[itemId, ref]}
      ask={() => api.openArtifactPage(itemId, ref)}
      source={<FileViewer file={{ ...artifact, type: "text" }} blob={blob} url={null} />}
    />
  );
}
