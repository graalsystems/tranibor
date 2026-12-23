// SPDX-License-Identifier: Apache-2.0
"use client";

import { ArtifactVersionView } from "@/components/ask/artifact-viewer";
import { ownerName, type SharedArtifactDetail } from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { MadeFrom } from "./made-from";
import { madeWhen } from "./shared-with-me";

/**
 * An artifact as a reader reads it (S95-07, ADR 0295 §9): who shared it, the one version they published, when it was made and published,
 * what that version was made from, and its content in the viewer its owner uses, read-only. Nothing else is asked
 * of the server and nothing else is drawn: no other version, no keeping, no sharing, no list of who else reads it.
 */
export function SharedArtifactView({ detail }: { detail: SharedArtifactDetail }) {
  const { t } = useMessages();
  const version = detail.published_version;
  const owner = ownerName(detail.owner);
  return (
    <div className="space-y-4" data-testid="shared-artifact">
      <div className="space-y-1 text-sm">
        <p className="font-medium" data-testid="shared-artifact-owner">
          {owner ? t("shell.artifacts.page.sharedBy", { name: owner }) : t("shell.artifacts.page.sharedBySomeone")}
        </p>
        <p className="text-xs text-ink-muted">{t("shell.artifacts.page.reader")}</p>
      </div>
      <MadeFrom as="h2" provenance={detail.revision.provenance} restricted={detail.restricted === true} />
      <div className="rounded-md border border-line bg-surface">
        <ArtifactVersionView
          artifact={{ id: detail.id, name: detail.title, title: detail.title, layout: detail.layout, type: detail.type }}
          version={version}
          revision={{ ...detail.revision, restricted: detail.restricted }}
          fromShown
          lead={
            <span data-testid="shared-artifact-version">
              {detail.published_at ? t("shell.artifacts.page.published", { n: version, date: shortDate(detail.published_at) }) : t("ask.artifactVersionN", { n: version })}
              {detail.revision.created_at && (
                <span data-testid="shared-artifact-made">
                  {" · "}
                  {t("shell.artifacts.page.made", { date: madeWhen(detail.revision.created_at, detail.published_at) })}
                </span>
              )}
            </span>
          }
        />
      </div>
    </div>
  );
}
