// SPDX-License-Identifier: Apache-2.0
"use client";

import { Alert, Code } from "@/components/ui";
import { withNodes } from "@/components/workflows/decision-calibration";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { Action } from "@/lib/types";

/**
 * One thing sent and never confirmed, as the effect's journal keeps it: a delivery through an outpost;
 * an effect that waited for its evidence (`awaited`); a write a plugin's server cannot tell about
 * (`server`).
 */
interface Sent {
  awaited?: boolean | null;
  detail?: string | null;
  server?: string | null;
  reason?: string | null;
  outpost?: string | null;
  endpoint?: string | null;
  operation?: string | null;
  instance_id?: string | null;
  claimed_at?: string | null;
  arguments_sha256?: string | null;
}

/** What an action in doubt sent and never saw answered: its own summary, else its journal's. */
export function sentInDoubt(action: Action): Sent[] {
  const summary = (
    action.result as { in_doubt?: { sent?: Sent[] } } | null | undefined
  )?.in_doubt?.sent;
  if (summary?.length) return summary;
  return (action.journal ?? [])
    .filter((effect) => effect.status === "in_doubt")
    .flatMap(
      (effect) =>
        (effect.result as { in_doubt?: Sent[] } | null | undefined)?.in_doubt ??
        [],
    );
}

/**
 * An action in doubt (ADR 0149, ADR 0394 §6): something was sent and nobody knows whether it was done,
 * so nothing replays it and nothing is undone. The note says what was sent and what a person does next:
 * settle it (`SettleInDoubt`, S65-26).
 */
export function InDoubt({ action }: { action: Action }) {
  const { t } = useMessages();
  if (action.status !== "in_doubt") return null;
  const sent = sentInDoubt(action);
  const awaited = sent.some((entry) => entry.awaited);
  const server = !awaited && sent.some((entry) => entry.server);
  const outpost = !awaited && !server;
  return (
    <Alert tone="warn" title={t("workflow.inDoubt.title")}>
      <div className="space-y-2" data-testid="in-doubt">
        <p>
          {t(
            awaited
              ? "workflow.inDoubt.explainAwaited"
              : server
                ? "workflow.inDoubt.explainServer"
                : "workflow.inDoubt.explain",
          )}
        </p>
        {!outpost && (
          <ul className="space-y-1 text-xs" data-testid="in-doubt-sent">
            {sent.map((entry, index) => (
              <li key={index} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                {entry.operation && <Code>{entry.operation}</Code>}
                {entry.server && <Code>{entry.server}</Code>}
                <span>{entry.reason ?? entry.detail}</span>
              </li>
            ))}
          </ul>
        )}
        {outpost && sent.length > 0 && (
          <ul className="space-y-1 text-xs" data-testid="in-doubt-sent">
            {sent.map((delivery, index) => (
              <li
                key={index}
                className="flex flex-wrap items-center gap-x-2 gap-y-0.5"
              >
                <Code>{delivery.operation ?? "—"}</Code>
                <span>
                  {withNodes(t("workflow.inDoubt.where"), {
                    outpost: <Code>{delivery.outpost ?? "—"}</Code>,
                    endpoint: <Code>{delivery.endpoint ?? "—"}</Code>,
                  })}
                </span>
                <span>
                  {withNodes(
                    t("workflow.inDoubt.taken", {
                      when: delivery.claimed_at
                        ? shortDate(delivery.claimed_at)
                        : t("workflow.inDoubt.unknownTime"),
                    }),
                    { instance: <Code>{delivery.instance_id ?? "—"}</Code> },
                  )}
                </span>
                {delivery.arguments_sha256 && (
                  <span title={delivery.arguments_sha256}>
                    {withNodes(t("workflow.inDoubt.arguments"), {
                      sha: (
                        <Code>{delivery.arguments_sha256.slice(0, 12)}</Code>
                      ),
                    })}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        <p>
          <strong>{t("workflow.inDoubt.whatToDo")}</strong>{" "}
          {t(outpost ? "workflow.inDoubt.next" : "workflow.inDoubt.nextElsewhere")}
        </p>
      </div>
    </Alert>
  );
}
