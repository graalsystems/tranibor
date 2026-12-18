// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState, type ReactNode } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { api, ApiError } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/** The API's word for "this work item has no money left: replaying it needs a top-up" (ADR 0047). */
function budgetSpent(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    cause.status === 409 &&
    (cause.problem.errors ?? []).some(
      (error) => (error as { code?: string }).code === "budget_spent",
    )
  );
}

/** An amount as a person types it, "2.5" or "2,5"; null when it is not a positive amount. */
export function amountOf(text: string): number | null {
  const written = text.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(written)) return null;
  const amount = Number(written);
  return amount > 0 ? amount : null;
}

/**
 * "Replay the stage", confirmed. When the API answers that the budget is spent, the confirmation stays
 * open and asks how much to add: the person who may replay may also grant the money, and the audit log
 * records it (ADR 0047). Before S27-17 the refusal told them to send `top_up_usd`, which no page could.
 */
export function ReplayStage({
  workItemId,
  question,
  onDone,
}: {
  workItemId: string;
  question: ReactNode;
  onDone?: () => void | Promise<unknown>;
}) {
  const { t } = useMessages();
  const [spent, setSpent] = useState(false);

  async function replay(typed: string) {
    try {
      await api.action(
        workItemId,
        "rerun_stage",
        spent ? (amountOf(typed) ?? undefined) : undefined,
      );
    } catch (cause) {
      if (!budgetSpent(cause)) throw cause;
      setSpent(true);
      throw new Error(t("item.topUpNeeded"), { cause });
    }
    setSpent(false);
    await onDone?.();
  }

  return (
    <ConfirmedGesture
      ton="accent"
      question={question}
      confirmer={spent ? t("item.topUpAndReplay") : t("item.replay")}
      reason={
        spent
          ? {
              label: t("item.topUpAmount"),
              required: true,
              accepts: (text) => amountOf(text) !== null,
              inputMode: "decimal",
            }
          : undefined
      }
      action={replay}
    >
      {t("item.replay")}
    </ConfirmedGesture>
  );
}
