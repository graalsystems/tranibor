// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { approvalsAsked, changeableCall } from "@/components/actions/approval-record";
import { mayLeaveLater, SendAt } from "@/components/actions/send-at";
import { ObjectFields } from "@/components/object-fields";
import { Button, ErrorNote, Input } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { connectLinksOf, serviceName, type ConnectLink } from "@/lib/assistants";
import { assistantsApi } from "@/lib/assistants-api";
import { connectHref } from "@/lib/connect-return";
import { useMessages } from "@/lib/i18n";
import { objectOf, rowsOf, type Row } from "@/lib/object-fields";
import type { Action } from "@/lib/types";

/** The accounts a refused approval asks the approver to connect; none for any other failure. */
function accountsToConnect(cause: unknown): ConnectLink[] {
  if (!(cause instanceof ApiError)) return [];
  const problem = cause.problem as { code?: unknown; connect_url?: unknown; accounts?: unknown };
  if (problem.code !== "account_not_connected") return [];
  const named = Array.isArray(problem.accounts) ? (problem.accounts as { connect_url?: unknown }[]) : [problem];
  return connectLinksOf(
    "",
    named.flatMap((a) => (typeof a?.connect_url === "string" ? [{ connect_url: a.connect_url }] : [])),
  );
}

/**
 * After the consent, the person is back on the action (#3919): says that the account she left to connect is
 * connected. `?connected=` only names it; the sentence is shown once her own accounts say so.
 */
function AccountConnected({ connectors }: { connectors: readonly string[] }) {
  const { t } = useMessages();
  const back = useSearchParams()?.get("connected") ?? null;
  const asked = back !== null && connectors.includes(back);
  const accounts = useQuery({
    queryKey: ["connected-accounts"],
    queryFn: assistantsApi.connectedAccounts,
    enabled: asked,
  });
  if (!asked || !accounts.data?.items.some((a) => a.connector === back && a.status === "connected")) return null;
  return (
    <p role="status" className="text-sm" data-testid="account-connected">
      {t("workflow.action.accountConnected", { service: serviceName(back) })}
    </p>
  );
}

/**
 * Deciding on an action (ADR 0035). Approving requires a recent authentication: the API answers
 * `step_up_required` beyond that, and the console goes through the IdP again then comes back here. Rejecting says
 * why: the button stays closed until there is a reason, which the agent that proposed the call reads (ADR 0251).
 * An agent's call under a rule of two approvals or more may be approved with changed arguments (ADR 0251 §5): the
 * approver corrects the call as it will run, one argument a row, and the API checks it as a new call; their approval
 * counts once and another approver confirms the changed call.
 * What a workflow sends may be approved now and leave at a date (ADR 0398, `send-at.tsx`).
 * A call to a service that answers a person only goes out as whoever approves it (ADR 0385): the page says so before
 * the decision, and an approver with no account there is refused with where to connect it, and comes back here.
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
  const [toConnect, setToConnect] = useState<ConnectLink[]>([]);
  const [occupe, setOccupe] = useState(false);
  const proposed = changeableCall(action);
  const [changes, setChanges] = useState<Row[] | null>(null);
  const [sendAt, setSendAt] = useState("");
  if (action.status !== "pending_approval") return null;
  const dated = mayLeaveLater(action) && sendAt !== "";
  const read = changes && objectOf(changes);
  const changed = read && "value" in read ? read.value : null;
  const sameAsProposed =
    changed != null && JSON.stringify(changed) === JSON.stringify(proposed);
  async function decider(
    decision: "approve" | "reject",
    args?: Record<string, unknown>,
  ) {
    setErreur(null);
    setToConnect([]);
    setOccupe(true);
    try {
      await api.decideAction(projet, action.id, {
        decision,
        ...(decision === "reject" ? { reason: raison } : {}),
        ...(args ? { arguments: args } : {}),
        // The field holds the approver's own time; the API is given the instant.
        ...(decision === "approve" && dated ? { send_at: new Date(sendAt).toISOString() } : {}),
      });
      setChanges(null);
      await client.invalidateQueries({
        queryKey: ["action", projet, action.id],
      });
      await client.invalidateQueries({ queryKey: ["actions", projet] });
      await client.invalidateQueries({ queryKey: ["org-actions"] });
    } catch (cause) {
      const missing = accountsToConnect(cause);
      if (missing.length) {
        setToConnect(missing);
        return;
      }
      setErreur(
        cause instanceof Error ? cause.message : t("workflow.action.refused"),
      );
    } finally {
      setOccupe(false);
    }
  }
  return (
    <div className="space-y-2" data-testid="decision">
      {!!action.called_as_approver?.length && (
        <p className="text-sm" data-testid="called-as-approver">
          {t("workflow.action.calledAsApprover", {
            services: action.called_as_approver.map(serviceName).join(", "),
          })}
        </p>
      )}
      <AccountConnected connectors={action.called_as_approver ?? []} />
      {mayLeaveLater(action) && <SendAt value={sendAt} onChange={setSendAt} />}
      <div className="flex flex-wrap items-end gap-2">
        <Button
          tone="primary"
          onClick={() => void decider("approve")}
          disabled={occupe}
        >
          {t(dated ? "workflow.action.approveForLater" : "workflow.action.approve")}
        </Button>
        {proposed && changes === null && (
          <Button
            onClick={() => setChanges(rowsOf(proposed))}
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
          <ObjectFields label={t("workflow.action.changedArguments")} rows={changes} onChange={setChanges} />
          <p className="text-xs text-ink-muted">
            {t("workflow.action.secondPerson")}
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
      {toConnect.map(({ connector, href }) => (
        <ErrorNote key={href}>
          {t("workflow.action.accountToConnect", { service: serviceName(connector) })}{" "}
          <Link
            href={connectHref(href, `/p/${projet}/actions/${action.id}?connected=${encodeURIComponent(connector)}`)}
            className="underline"
          >
            {t("workflow.action.connectAccount")}
          </Link>
        </ErrorNote>
      ))}
    </div>
  );
}
