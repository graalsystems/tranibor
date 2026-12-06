// SPDX-License-Identifier: Apache-2.0
/**
 * A request that waits for the person, in the discussion (S63-64, ADR 0163 amended, ADR 0235).
 *
 * The assistant's `draft_decision` leaves a DRAFT, shown here labelled "To review" with its note (and the [n]
 * evidence it cites, which the answer above lists). The decision is the person's click on the same
 * `DecisionBar` as the ticket page: the same route, session, auth_time and re-authentication. Nothing here
 * decides on its own: taking the draft fills the form, discarding removes it.
 */
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { DecisionBar } from "@/components/decision-bar";
import { Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { DecisionDraft } from "@/lib/types";

export function DecisionInline({
  itemId,
  requestId,
  onPrepare,
}: {
  itemId: string;
  requestId: string;
  /** "Prepare my answer": asks the assistant for a draft on this waiting request. */
  onPrepare?: (key: string) => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [taken, setTaken] = useState<DecisionDraft | null>(null);
  const [rev, setRev] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const item = useQuery({
    queryKey: ["work-item", itemId],
    queryFn: () => api.workItem(itemId),
  });
  const request = item.data?.pending_request;
  if (!item.data) return null;
  const refresh = () => client.invalidateQueries({ queryKey: ["work-item", itemId] });
  if (!request || request.id !== requestId || request.decided_at) {
    return (
      <p className="text-sm text-ink-muted" data-testid="decision-inline-settled">
        {t("ask.decision.settled", { key: item.data.tracker_key })}
      </p>
    );
  }
  const draft = request.draft ?? null;

  async function discard() {
    setError(null);
    try {
      await api.discardDraft(itemId, requestId);
      setTaken(null);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("ask.decisionDraftKept"));
    }
  }

  return (
    <div className="space-y-2 text-sm" data-testid="decision-inline">
      <p className="font-medium">{item.data.tracker_key}</p>
      {draft ? (
        <div className="rounded-md border border-dashed border-line p-3" data-testid="decision-inline-draft">
          <p className="mb-1">
            <span className="rounded bg-surface-sunken px-1.5 py-0.5 text-xs font-medium" data-testid="decision-inline-label">
              {t("ask.decision.toReview")}
            </span>{" "}
            {draft.summary}
          </p>
          {draft.note && (
            <blockquote className="mb-2 border-l-2 border-line pl-2 text-ink-muted" data-testid="decision-inline-note">
              {draft.note}
            </blockquote>
          )}
          <p className="mb-2 text-xs text-ink-muted">{t("ask.decision.nothingDecided")}</p>
          <div className="flex flex-wrap gap-2">
            <Button
              onClick={() => {
                setTaken(draft);
                setRev((n) => n + 1);
              }}
            >
              {t("ask.decision.take")}
            </Button>
            <Button onClick={() => void discard()}>{t("ask.decision.discard")}</Button>
          </div>
        </div>
      ) : (
        onPrepare && (
          <Button onClick={() => onPrepare(item.data.tracker_key)}>{t("ask.decision.prepare")}</Button>
        )
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <DecisionBar
        key={rev}
        itemId={itemId}
        kind={request.kind === "scope_change" ? "approval" : request.kind}
        request={request}
        taken={taken}
        onDone={() => void refresh()}
      />
    </div>
  );
}
