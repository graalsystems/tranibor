// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ActionDiff } from "@/components/assistants/action-diff";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, Card, ErrorNote } from "@/components/ui";
import { REASON_MAX } from "@/lib/activity";
import { assistantsApi, type ConversationAction } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/**
 * A change the assistant proposes, in plain words: what it would do, and that nothing happens before the
 * person decides. Confirming or refusing is the person's; the details (the exact request) are one click away.
 */
export function ProposalCard({
  action,
  conversation,
  onDecided,
}: {
  action: ConversationAction;
  conversation: string;
  onDecided: () => void;
}) {
  const { t } = useMessages();
  const [error, setError] = useState<string | null>(null);
  async function confirm() {
    setError(null);
    try {
      await assistantsApi.confirmAction(conversation, action.id);
      onDecided();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("ask.feedbackFailed"));
    }
  }
  // ADR 0158: starting a piece of work happens in the person's name, once they confirm.
  const start = action.kind === "launch";
  const target = (action.target ?? {}) as { project?: string; workflow?: string };
  return (
    <Card
      padding="sm"
      title={start ? t("ask.proposalStart") : t("ask.proposalWrite")}
      eyebrow={start ? `${target.workflow ?? ""} · ${target.project ?? ""}` : undefined}
    >
      <p className="text-sm">{action.summary}</p>
      <p className="mt-1 text-xs text-ink-muted">{t("ask.proposalSafe")}</p>
      {start && <p className="mt-1 text-xs text-ink-muted">{t("ask.proposalStartNote")}</p>}
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer">{t("ask.proposalDetails")}</summary>
        <dl className="mt-1 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 rounded bg-surface-muted p-2">
          {Object.entries(action.arguments ?? {}).map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-ink-muted">{name.replace(/_/g, " ")}</dt>
              <dd className="break-words">{typeof value === "string" ? value : typeof value === "object" && value !== null ? Object.values(value).join(", ") : String(value)}</dd>
            </div>
          ))}
        </dl>
      </details>
      <ActionDiff diff={action.diff} />
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" tone="primary" onClick={() => void confirm()}>
          {t("ask.proposalConfirm")}
        </Button>
        {/* A refusal says why, like every other rejection (ADR 0154 §7): nothing is sent without it. */}
        <ConfirmedGesture
          question={t("ask.proposalRefuseQuestion")}
          confirmer={t("ask.proposalRefuse")}
          ton="default"
          reason={{ label: t("ask.proposalReason"), required: true, maxLength: REASON_MAX }}
          action={(reason) => assistantsApi.refuseAction(conversation, action.id, reason)}
          onDone={onDecided}
        >
          {t("ask.proposalRefuse")}
        </ConfirmedGesture>
      </div>
    </Card>
  );
}
