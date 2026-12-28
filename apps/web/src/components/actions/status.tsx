// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge } from "@/components/ui";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { runStatusWord } from "@/lib/statuses";

const english: Translate = (key, values) => translate("en", key, values);

const TON: Record<string, "neutral" | "accent" | "ok" | "warn" | "danger"> = {
  pending_approval: "warn",
  approved: "accent",
  running: "accent",
  awaiting_evidence: "warn",
  succeeded: "ok",
  rejected: "neutral",
  failed: "danger",
  // Sent, and nobody knows whether it was executed (ADR 0149): not a failure, a person looks.
  in_doubt: "warn",
  done: "ok",
  started: "accent",
  compensated: "warn",
  compensation_failed: "danger",
  left_as_is: "neutral",
};

/**
 * The error the journal keeps for an effect that declares no compensation (`compensate_effect`): nothing was
 * tried, so nothing failed. A read has nothing to undo; the page says it was left as it is, not in red.
 */
export const NOTHING_UNDOES_IT = "no compensation declared";

/** The status of an action or an effect, said with its tone. */
export function Status({ statut }: { statut: string }) {
  const { t } = useMessages();
  return (
    <Badge tone={TON[statut] ?? "neutral"}>{runStatusWord(statut, t)}</Badge>
  );
}

/** Who proposed: a person, an agent from the registry (`agent:<slug>`), or a job step of the
 * workflow (`job:<actor>`, ADR 0056), which has no registry agent (#1364). */
export function propose(
  par: Record<string, unknown> | undefined,
  t: Translate = english,
): string {
  const id = String(par?.id ?? "—");
  if (par?.kind === "agent" && id.startsWith("agent:"))
    return t("workflow.status.byAgent", { agent: id.slice("agent:".length) });
  if (par?.kind === "job" && id.startsWith("job:"))
    return t("workflow.status.byJob", { job: id.slice("job:".length) });
  return id;
}
