// SPDX-License-Identifier: Apache-2.0
"use client";

import { Alert, Badge, Card } from "@/components/ui";
import { duration, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  remoteReasonText,
  shortDigest,
  type RemoteTask,
} from "@/lib/remote-run";
import { runStatusWord } from "@/lib/statuses";

/**
 * The remote agent's side of a run (ADR 0062): where the step went, the task it created, the states
 * the task went through and how it ended. What a remote agent says of itself is declared, never
 * measured; the card and the digest are what the platform checked.
 */
export function RemoteTaskCard({ task }: { task: RemoteTask }) {
  const { t } = useMessages();
  const failed = task.reason !== null;
  return (
    <Card
      title={t("agents.newRemote.crumb")}
      action={<Badge tone="accent">{t("agents.page.remote")}</Badge>}
      data-testid="remote-task"
    >
      <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-ink-muted">{t("agents.remote.endpoint")}</dt>
          <dd className="break-all font-mono" data-verbatim>
            {task.endpoint || "—"}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">{t("agents.remote.skill")}</dt>
          <dd className="font-mono">{task.skill ?? t("agents.remote.any")}</dd>
        </div>
        <div>
          <dt className="text-ink-muted">{t("agents.remote.task")}</dt>
          <dd className="break-all font-mono" data-testid="remote-task-id">
            {task.taskId ?? t("agents.remote.nothingSent")}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">{t("agents.remote.card")}</dt>
          <dd className="font-mono" title={task.cardDigest ?? undefined}>
            {shortDigest(task.cardDigest)}
            {task.protocolVersion ? ` · A2A ${task.protocolVersion}` : ""}
          </dd>
        </div>
      </dl>
      {task.states.length > 0 && (
        <ol
          className="mt-3 flex flex-wrap items-center gap-2 text-xs"
          aria-label={t("agents.remote.states")}
          data-testid="remote-states"
        >
          {task.states.map((step, index) => (
            <li
              key={`${step.state}-${index}`}
              className="flex items-center gap-2"
            >
              {index > 0 && (
                <span aria-hidden="true" className="text-ink-subtle">
                  →
                </span>
              )}
              <span className="rounded border border-line px-2 py-0.5">
                {runStatusWord(step.state, t)}
                <span className="ml-1 text-ink-subtle">
                  {shortDate(step.ts)}
                </span>
              </span>
            </li>
          ))}
        </ol>
      )}
      {task.finalState && (
        <p className="mt-3 text-xs text-ink-muted" data-testid="remote-final">
          {t("agents.remote.ended")}{" "}
          <span className="font-medium text-ink">{runStatusWord(task.finalState, t)}</span>
          {task.durationS !== null
            ? t("agents.remote.after", { duration: duration(task.durationS) })
            : ""}
        </p>
      )}
      {failed && (
        <div className="mt-3" data-testid="remote-reason">
          <Alert tone="warn">{remoteReasonText(task.reason)}</Alert>
        </div>
      )}
      {task.cardChanged && (
        <p
          className="mt-2 font-mono text-xs text-ink-muted"
          data-testid="remote-drift"
        >
          {t("agents.remote.drift", {
            pinned: shortDigest(task.cardChanged.pinned),
            now: shortDigest(task.cardChanged.now),
          })}
        </p>
      )}
    </Card>
  );
}
