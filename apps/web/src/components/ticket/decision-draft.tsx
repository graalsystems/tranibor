// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { DecisionDraft, DecisionDraftVia } from "@/lib/types";

const english: Translate = (key, values) => translate("en", key, values);

/** Who drafted it, in words: the client (a token's name or an OAuth client), and the agent it acts as. */
export function draftedVia(
  via: DecisionDraftVia,
  t: Translate = english,
): string {
  if (via.door === "ask") return t("workflow.draftCard.viaAsk");
  const client = via.client
    ? t("workflow.draftCard.theClient", { client: via.client })
    : t("workflow.draftCard.aClient");
  return via.agent
    ? t("workflow.draftCard.withAgent", { client, agent: via.agent })
    : client;
}

const KIND_WORDS: Record<DecisionDraft["kind"], MessageKey> = {
  approve: "workflow.draftCard.approve",
  reject: "workflow.draftCard.sendBack",
  answer: "workflow.draftCard.answer",
  complete: "workflow.draftCard.doTask",
};

/**
 * The draft a person's client deposited through the MCP door (ADR 0163): what it proposes, who made it and
 * through what, and its note — written by the client, shown as data. **Take** fills the decision's form below
 * (the person still decides, and attests, there); **Discard** removes the draft, audited. Neither decides.
 */
export function DecisionDraftCard({
  itemId,
  requestId,
  draft,
  onTake,
  onDone,
}: {
  itemId: string;
  requestId: string;
  draft: DecisionDraft;
  onTake: (draft: DecisionDraft) => void;
  onDone: () => unknown;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function discard() {
    setBusy(true);
    setError(null);
    try {
      await api.discardDraft(itemId, requestId);
      await onDone();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("workflow.draftCard.notDiscarded"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="mb-3 rounded-md border border-dashed border-line p-3 text-sm"
      data-testid="decision-draft"
    >
      <p className="mb-1">
        <strong>{t("workflow.draftCard.draft")}</strong>
        {t("workflow.draftCard.proposesTo")}{" "}
        <strong>{t(KIND_WORDS[draft.kind])}</strong>
        <span className="text-ink-muted">
          {" "}
          {t("workflow.draftCard.preparedBy", {
            via: draftedVia(draft.via, t),
            by: draft.by,
          })}{" "}
          {relative(draft.at)}
        </span>
      </p>
      <p className="mb-1 break-words" data-testid="decision-draft-summary">
        {draft.summary}
      </p>
      {draft.note && (
        <blockquote
          className="mb-2 border-l-2 border-line pl-2 text-ink-muted"
          data-testid="decision-draft-note"
        >
          {draft.note}
        </blockquote>
      )}
      <p className="mb-2 text-xs text-ink-muted">
        {t("workflow.draftCard.nothingDecided")}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => onTake(draft)}>
          {t("workflow.draftCard.take")}
        </Button>
        <Button disabled={busy} onClick={discard}>
          {t("workflow.draftCard.discard")}
        </Button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
