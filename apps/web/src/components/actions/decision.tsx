// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { approvalsAsked, changeableCall } from "@/components/actions/approval-record";
import { parsedJsonObject } from "@/components/connectors/approval-condition";
import { Button, ErrorNote, Input, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { Action } from "@/lib/types";

/**
 * Deciding on an action (ADR 0035). Approving requires a recent authentication: the API answers
 * `step_up_required` beyond that, and the console goes through the IdP again then comes back here. Rejecting says
 * why: the button stays closed until there is a reason, which the agent that proposed the call reads (ADR 0251).
 * An agent's call under a rule of two approvals or more may be approved with changed arguments (ADR 0251 §5): the
 * approver writes the call as it will run, as JSON the API checks as a new call; their approval counts once and
 * another approver confirms the changed call.
 */
export function DecisionDAction({
  projet,
  action,
}: {
  projet: string;
  action: Action;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [raison, setRaison] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);
  const proposed = changeableCall(action);
  const [changes, setChanges] = useState<string | null>(null);
  if (action.status !== "pending_approval") return null;
  const changed = changes === null ? null : parsedArguments(changes);
  const sameAsProposed =
    changed != null && JSON.stringify(changed) === JSON.stringify(proposed);
  async function decider(
    decision: "approve" | "reject",
    args?: Record<string, unknown>,
  ) {
    setErreur(null);
    setOccupe(true);
    try {
      await api.decideAction(projet, action.id, {
        decision,
        ...(decision === "reject" ? { reason: raison } : {}),
        ...(args ? { arguments: args } : {}),
      });
      setChanges(null);
      await client.invalidateQueries({
        queryKey: ["action", projet, action.id],
      });
      await client.invalidateQueries({ queryKey: ["actions", projet] });
      await client.invalidateQueries({ queryKey: ["org-actions"] });
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("workflow.action.refused"),
      );
    } finally {
      setOccupe(false);
    }
  }
  return (
    <div className="space-y-2" data-testid="decision">
      <div className="flex flex-wrap items-end gap-2">
        <Button
          tone="primary"
          onClick={() => void decider("approve")}
          disabled={occupe}
        >
          {t("workflow.action.approve")}
        </Button>
        {proposed && changes === null && (
          <Button
            onClick={() => setChanges(JSON.stringify(proposed, null, 2))}
            disabled={occupe}
          >
            {t("workflow.action.approveWithChanges")}
          </Button>
        )}
        <div className="flex-1 space-y-1">
          {action.origin === "tool" && (
            <p
              className="text-xs text-ink-muted"
              data-testid="agent-reads-reason"
            >
              {t("workflow.action.agentReadsReason")}
            </p>
          )}
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.action.reasonToReject")}
            </span>
            <Input
              className="w-full"
              value={raison}
              onChange={(event) => setRaison(event.target.value)}
            />
          </label>
        </div>
        <Button
          tone="danger"
          onClick={() => void decider("reject")}
          disabled={occupe || !raison.trim()}
        >
          {t("workflow.action.reject")}
        </Button>
      </div>
      {proposed && changes !== null && (
        <div className="space-y-1" data-testid="approve-with-changes">
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.action.changedArguments")}
            </span>
            <Textarea
              className="w-full font-mono text-xs"
              rows={6}
              value={changes}
              aria-invalid={changed === null}
              onChange={(event) => setChanges(event.target.value)}
            />
          </label>
          <p className="text-xs text-ink-muted">
            {changed === null
              ? t("workflow.action.notAnObject")
              : t("workflow.action.secondPerson")}
          </p>
          <div className="flex gap-2">
            <Button
              tone="primary"
              disabled={occupe || changed === null || sameAsProposed}
              onClick={() => changed && void decider("approve", changed)}
            >
              {t("workflow.action.approveChanged")}
            </Button>
            <Button onClick={() => setChanges(null)} disabled={occupe}>
              {t("workflow.action.cancelChanges")}
            </Button>
          </div>
        </div>
      )}
      {!proposed && action.origin === "tool" && approvalsAsked(action) < 2 && (
        <p className="text-xs text-ink-muted" data-testid="no-change-under-one">
          {t("workflow.action.oneApprovalNoChange")}
        </p>
      )}
      <p className="text-xs text-ink-muted" data-testid="decision-rules">
        {/* Without `step_up_minutes`, the rule does not require a recent authentication (S20-08): do not
                promise a detour through the IdP that will not happen. */}
        {action.approval?.step_up_minutes != null
          ? `${t("workflow.action.stepUp", { minutes: String(action.approval.step_up_minutes) })} `
          : ""}
        {t("workflow.action.cannotDecide")}
      </p>
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
    </div>
  );
}

/** The changed arguments as written: a JSON object, else null (the button stays closed). */
export const parsedArguments = parsedJsonObject;
