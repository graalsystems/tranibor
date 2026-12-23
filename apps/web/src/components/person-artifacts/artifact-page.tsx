// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { titleOf } from "@/components/ask/artifact-cards";
import { artifactKey } from "@/components/ask/artifact-keys";
import { ArtifactViewer } from "@/components/ask/artifact-viewer";
import { OrgPageHeader } from "@/components/org-page-header";
import { buttonClasses, Empty, ErrorNote, ReadState } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi, isShared, type ArtifactHeadDetail } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { Automation } from "./automation";
import { DiscussTool } from "./discuss-tool";
import { RecipeParams } from "./recipe-params";
import { SharedArtifactView } from "./shared-artifact";
import { ToolOffers } from "./tool-offers";

/**
 * An artifact on a page of its own (S95-07, ADR 0295 §9 and §11): where the notice of a share leads, and where a
 * row of either list of the Artifacts page opens. The server says what the person is to it (`access`): its owner gets the viewer
 * they have everywhere, a reader the published version, who shared it and what it was made from. An artifact that
 * does not exist and one that is not shared with the person are answered alike by the server (404), and are said
 * alike here. With `run`, its owner's page opens that run of its recipe (S102-08).
 */
export function ArtifactPage({ id, run }: { id: string; run?: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const read = useQuery({
    queryKey: ["artifact-page", id],
    queryFn: async () => {
      const answer = await assistantsApi.artifact(id);
      // The owner's viewer reads the head under its own key: it finds this answer there and asks nothing twice.
      if (!isShared(answer)) client.setQueryData(artifactKey(id, answer.version ?? 0), answer);
      return answer;
    },
    retry: false,
  });
  const artifacts = (
    <Link href="/artifacts" className="text-ink-muted">
      {t("shell.artifacts.title")}
    </Link>
  );
  if (read.error instanceof ApiError && read.error.status === 404) {
    return (
      <div className="space-y-6">
        <OrgPageHeader eyebrow={artifacts} title={t("shell.artifacts.title")} />
        <Empty>
          <strong className="block" data-testid="artifact-missing">
            {t("shell.artifacts.page.missing")}
          </strong>
          <Link href="/artifacts" className={buttonClasses("secondary", "sm", "mt-3")}>
            {t("shell.artifacts.page.back")}
          </Link>
        </Empty>
      </div>
    );
  }
  if (read.error) return <ErrorNote>{String(read.error)}</ErrorNote>;
  if (!read.data) return <ReadState lecture={read} quoi={t("shell.artifacts.page.read")} />;
  const answer = read.data;
  return (
    <div className="space-y-6">
      <OrgPageHeader eyebrow={artifacts} title={<span data-verbatim>{isShared(answer) ? answer.title : titleOf(answer)}</span>} />
      {isShared(answer) ? <SharedArtifactView detail={answer} /> : <OwnedArtifact head={answer} run={run} />}
    </div>
  );
}

/** Its owner's view: the viewer of the Ask panel, on the version the address names (`?version=`, as the links Ask
 * writes do) or the latest, until they choose another, and, when a make wrote it, its recipe (an automation's page)
 * and the form of its parameters. */
function OwnedArtifact({ head, run }: { head: ArtifactHeadDetail; run?: string }) {
  const { t } = useMessages();
  const asked = Number(useSearchParams().get("version"));
  // Null follows the latest; so does an address that names a version the artifact does not have.
  const [chosen, setChosen] = useState<number | null>(head.versions.items.some((each) => each.version === asked) ? asked : null);
  function choose(version: number) {
    const next = version === head.version ? null : version;
    setChosen(next);
    // The address follows the version in view, so that it can be given to someone; nothing is loaded again for it.
    window.history.replaceState(null, "", window.location.pathname + (next === null ? "" : `?version=${next}`));
  }
  if (head.version == null) return <Empty>{t("shell.artifacts.page.empty")}</Empty>;
  return (
    <div className="space-y-6">
      <div className="rounded-md border border-line bg-surface" data-testid="owned-artifact">
        <ArtifactViewer artifact={head} version={chosen ?? head.version} latest={head.version} onSelect={(next) => choose(next.version)} />
      </div>
      {/* Its recipe, when a make wrote it: run, schedule, revisions, last batch (S102-06, ADR 0334); nothing otherwise. */}
      <Automation artifact={head.id} run={run} />
      {/* Back to the discussion that wrote it, or a new one when that is gone (S102-19, ADR 0341 §4); nothing without a recipe. */}
      <DiscussTool head={head} />
      {/* The form of its recipe, when a make wrote it with parameters (S102-05, ADR 0334 §5); nothing otherwise. */}
      <RecipeParams artifact={head.id} />
      {/* Its offers to groups, or the tool a copy follows (S102-11, ADR 0338 §1); nothing without a recipe. */}
      <ToolOffers artifact={head.id} />
    </div>
  );
}
