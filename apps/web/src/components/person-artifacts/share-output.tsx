// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Share2 } from "lucide-react";
import { useId, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Artifact } from "@/lib/types";
import { artifactSharesKey, sharedStateOf } from "./copied-from";
import { ShareDialog } from "./share-dialog";

/** What a ticket is judged by and its diff are read on the ticket: no copy is made of them. */
const NOT_SHARED: readonly string[] = ["level", "metric", "keyvalue", "diff"];
/** Whether the server makes a copy of this output to share it: not a file somebody handed to the ticket either. */
export const isSharedOutput = (artifact: Artifact) => !artifact.handed_by && !NOT_SHARED.includes(artifact.type);

/**
 * Sharing one output of a ticket with people who do not read the ticket (S95-11, ADR 0295 §14): whether the person
 * shares it already, which version of the TICKET its readers see, and the dialog every artifact is shared with.
 * Only their own share is known here: the server never says that a colleague shares the same output.
 */
export function ShareOutput({ itemId, slug, artifact, latest }: { itemId: string; slug: string; artifact: Artifact; latest: number }) {
  const { t } = useMessages();
  const { orgs } = useSession();
  const hint = useId();
  const [open, setOpen] = useState(false);
  const shares = useQuery({ queryKey: artifactSharesKey(itemId), queryFn: () => api.artifactShares(itemId), retry: false });
  // The ticket's own organisation, which may not be the one in view: its setting, its members, its projects.
  const project = useQuery({ queryKey: ["project", slug], queryFn: () => api.project(slug) });
  const org = project.data?.org;
  const mine = shares.data?.find((share) => share.output === artifact.name);
  const off = !mine && orgs?.find((each) => each.slug === org)?.artifacts_sharing === "off";
  const ticket = {
    item: itemId,
    output: artifact.name,
    latest,
    published: mine?.published_version ?? null,
    suspended: mine?.suspended === true,
  };
  return (
    <div className="space-y-2" data-testid="share-output">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
        <Button size="sm" aria-describedby={hint} disabled={!shares.data || !org || off} onClick={() => setOpen(true)}>
          <Share2 size={14} aria-hidden />
          {t("ask.artifactShare")}
        </Button>
        <span id={hint} className="min-w-0 flex-1" data-testid="output-shared-state">
          {off ? t("ask.artifactShareOff") : mine ? sharedStateOf(ticket, t) : t("shell.artifacts.output.notShared")}
        </span>
      </div>
      {shares.error && <ErrorNote>{t("shell.artifacts.share.failed", { reason: shares.error.message })}</ErrorNote>}
      {open && org && <ShareDialog id={mine?.artifact_id ?? null} org={org} name={artifact.name} version={artifact.version} ticket={ticket} onClose={() => setOpen(false)} />}
    </div>
  );
}
