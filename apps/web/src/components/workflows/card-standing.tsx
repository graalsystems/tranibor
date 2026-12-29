// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Fragment, useState } from "react";
import { rich } from "@/components/project/rich";
import { Button } from "@/components/ui";
import { isReadyToStart, openBlockers } from "@/components/workflows/board";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { WorkItemDto } from "@/lib/types";

type Pause = WorkItemDto["pause"];

/** "Paused by Ada Lovelace 3 minutes ago", "Paused 3 minutes ago" when nobody is named, "Paused" without a record. */
function pausedLine(pause: Pause, t: ReturnType<typeof useMessages>["t"]): string {
  if (!pause) return t("next.paused.title");
  const who = pause.by_name || pause.by;
  return who
    ? t("workflow.board.pausedBy", { name: who, when: relative(pause.at) })
    : t("workflow.board.pausedAt", { when: relative(pause.at) });
}

/**
 * Where a card's ticket stands (ADR 0308 §3): the open work items it waits for, as links; or "Ready to
 * start" with a Start button when nothing blocks a ticket that never started; a pause's reason, who paused
 * it and when, with a Resume button. A start or a resume the platform refuses (a 409 naming the blockers)
 * says the server's sentence on the card.
 */
export function CardStanding({
  slug,
  item,
  onDone,
}: {
  slug: string;
  item: WorkItemDto;
  onDone: () => void;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const blockers = openBlockers(item);
  const act = async (action: "mark_agent_ready" | "resume") => {
    setBusy(true);
    setRefusal(null);
    try {
      await api.action(item.id, action);
      onDone();
    } catch (cause) {
      setRefusal(cause instanceof Error ? cause.message : t("workflow.board.refused"));
    } finally {
      setBusy(false);
    }
  };
  // An ended ticket waits for nothing and takes no gesture: no blocker, no Resume.
  if (item.closed_at) return null;
  const refused = refusal && (
    <p role="alert" className="text-xs text-danger-text" data-testid="card-refusal">
      {refusal}
    </p>
  );
  return (
    <>
      {blockers.length > 0 && (
        <p className="mt-1 text-xs text-ink-muted" data-testid="card-blocked">
          {rich(t("workflow.board.blockedBy"), {
            keys: blockers.map((blocker, index) => (
              <Fragment key={blocker.id}>
                {index > 0 && ", "}
                <Link
                  href={`/p/${blocker.project_slug}/items/${blocker.id}`}
                  title={
                    blocker.project_slug === slug
                      ? blocker.title
                      : t("workflow.board.blockerElsewhere", { project: blocker.project_slug })
                  }
                  className="font-mono"
                >
                  {blocker.tracker_key}
                </Link>
              </Fragment>
            )),
          })}
          {item.start_when_unblocked && (
            <span className="block" data-testid="card-starts-when-unblocked">
              {t(
                item.paused
                  ? "workflow.board.resumesWhenUnblocked"
                  : "workflow.board.startsWhenUnblocked",
              )}
            </span>
          )}
        </p>
      )}
      {isReadyToStart(item) && (
        <div className="mt-2 flex items-center gap-2" data-testid="card-ready">
          <span className="text-xs font-medium text-ink">
            {t("workflow.board.readyToStart")}
          </span>
          <span className="ml-auto">
            <Button
              size="sm"
              tone="accent"
              disabled={busy}
              onClick={() => void act("mark_agent_ready")}
            >
              {t("item.start")}
            </Button>
          </span>
        </div>
      )}
      {item.paused && !item.redacted && (
        <div
          className="mt-2 space-y-1 border border-line border-l-2 bg-surface p-2"
          data-testid="card-paused"
        >
          <p className="text-xs text-ink-muted" data-verbatim>
            {pausedLine(item.pause, t)}
          </p>
          {item.pause?.reason && (
            <p className="text-xs text-ink" data-testid="card-pause-reason" data-verbatim>
              {item.pause.reason}
            </p>
          )}
          <Button size="sm" disabled={busy} onClick={() => void act("resume")}>
            {t("item.resume")}
          </Button>
        </div>
      )}
      {refused}
    </>
  );
}
