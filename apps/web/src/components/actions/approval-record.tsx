// SPDX-License-Identifier: Apache-2.0
"use client";

import { levelName } from "@/components/connectors/approval-condition";
import { Alert } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { ROLES } from "@/lib/roles";
import type { Action } from "@/lib/types";

type Decision = NonNullable<Action["decisions"]>[number] & {
  arguments?: Record<string, unknown> | null;
  replaces?: Record<string, unknown> | null;
};

const decisionsOf = (action: Action): Decision[] => (action.decisions ?? []) as Decision[];

/** The decisions about the call as it now stands: from the last change of its arguments on (ADR 0251 §5). */
export function sinceTheLastChange(decisions: Decision[]): Decision[] {
  let last = 0;
  decisions.forEach((d, index) => {
    if (d.arguments != null) last = index;
  });
  return decisions.slice(last);
}

/** How many approvals the action's rule asks for, as the API reads it: the largest `min`, at least one. */
export function approvalsAsked(action: Action): number {
  const approvers = (action.approval?.approvers as { min?: number }[] | undefined) ?? [];
  return Math.max(1, ...approvers.map((a) => Number(a.min ?? 1)));
}

/**
 * Whether an approver may approve with changed arguments (ADR 0251 §5): a call an agent's run proposed, of one
 * `connector.call`, under a rule of at least two approvals (the changer's and a second person's). The API
 * decides; the console only does not offer what it would refuse.
 */
export function changeableCall(action: Action): Record<string, unknown> | null {
  if (action.origin !== "tool" || !action.run_id || approvalsAsked(action) < 2) return null;
  const calls = (action.effects ?? []).filter((e) => e.effect === "connector.call");
  if (calls.length !== 1) return null;
  const target = (calls[0]!.with ?? {}) as { arguments?: Record<string, unknown> };
  return target.arguments ?? {};
}

/**
 * Why a person decides this call (ADR 0250 §5): the level whose approval condition matched and the argument
 * that made it match. The approver reads it before anything else.
 */
export function ApprovalReason({ action }: { action: Action }) {
  const { t } = useMessages();
  const why = action.approval?.reason as { level?: string; path?: string } | undefined;
  if (!why || typeof why !== "object" || !why.level) return null;
  return (
    <div data-testid="approval-reason">
      <Alert tone="waiting" title={t("project.action.whyAPerson")}>
        {t("project.action.conditionMatched", { level: levelName(why.level, t), path: why.path ?? "/" })}
      </Alert>
    </div>
  );
}

/** Who the rule asks, and how many approvals stand for the call as it is now. */
export function ApprovalRule({ action }: { action: Action }) {
  const { t } = useMessages();
  const approvers = (action.approval?.approvers as { role?: string; group?: string | null; min?: number }[] | undefined) ?? [];
  const asked = approvalsAsked(action);
  const given = new Set(
    sinceTheLastChange(decisionsOf(action))
      .filter((d) => d.decision === "approve")
      .map((d) => String(d.by).toLowerCase()),
  ).size;
  const roles = approvers
    .map((a) =>
      [
        a.role && (ROLES as readonly string[]).includes(a.role)
          ? t(`project.people.role.${a.role}One` as MessageKey)
          : (a.role ?? ""),
        a.group ? t("project.action.inGroup", { group: a.group }) : "",
      ]
        .filter(Boolean)
        .join(" "),
    )
    .filter(Boolean);
  return (
    <p className="text-xs text-ink-muted" data-testid="approval-rule">
      {t("project.action.rule", { asked, roles: roles.join(", ") || t("project.people.role.project_ownerOne") })}
      {action.status === "pending_approval" ? ` ${t("project.action.approvalsGiven", { given, asked })}` : ""}
    </p>
  );
}

const shown = (value: unknown): string => (value === undefined ? "—" : JSON.stringify(value));

/** The arguments an approver changed (ADR 0251 §5): each changed argument, as proposed and as it will run. */
export function ArgumentChange({ decision, index }: { decision: Decision; index: number }) {
  const { t } = useMessages();
  if (decision.arguments == null) return null;
  const before = decision.replaces ?? {};
  const after = decision.arguments;
  const names = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(
    (name) => shown(before[name]) !== shown(after[name]),
  );
  return (
    <div className="mt-1 text-xs" data-testid={`argument-change-${index}`}>
      <p className="text-ink-muted">{t("project.action.changedArguments", { by: String(decision.by) })}</p>
      <table className="mt-1 text-xs">
        <thead className="text-left text-ink-muted">
          <tr>
            <th className="pr-3 font-normal">{t("project.action.argument")}</th>
            <th className="pr-3 font-normal">{t("project.action.proposed")}</th>
            <th className="font-normal">{t("project.action.changedTo")}</th>
          </tr>
        </thead>
        <tbody>
          {names.map((name) => (
            <tr key={name}>
              <td className="pr-3 font-mono">{name}</td>
              <td className="pr-3 font-mono line-through" data-verbatim>
                {shown(before[name])}
              </td>
              <td className="font-mono" data-verbatim>
                {shown(after[name])}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Where a change of arguments stands (ADR 0251 §5): the changer's approval counts once, and another approver
 * must confirm the changed call. Waiting, or confirmed by whom.
 */
export function ChangeConfirmation({ action }: { action: Action }) {
  const { t } = useMessages();
  const standing = sinceTheLastChange(decisionsOf(action));
  const change = standing[0];
  if (!change || change.arguments == null) return null;
  const confirmers = standing
    .slice(1)
    .filter((d) => d.decision === "approve")
    .map((d) => String(d.by));
  const rejecter = standing.slice(1).find((d) => d.decision === "reject");
  return (
    <p className="mt-2 text-sm" data-testid="change-confirmation">
      {rejecter
        ? t("project.action.changeRejected", { by: String(rejecter.by) })
        : confirmers.length > 0
          ? t("project.action.changeConfirmed", { by: confirmers.join(", ") })
          : t("project.action.changeWaits", { by: String(change.by) })}
    </p>
  );
}

/** A rejection's reason, which the agent that proposed the call reads (ADR 0251). */
export function RejectionReason({ action }: { action: Action }) {
  const { t } = useMessages();
  if (action.status !== "rejected") return null;
  const rejection = [...decisionsOf(action)].reverse().find((d) => d.decision === "reject");
  if (!rejection?.reason) return null;
  return (
    <div className="mb-2" data-testid="rejection-reason">
      <Alert tone="danger" title={t("project.action.rejectedBy", { by: String(rejection.by) })}>
        <span data-verbatim>{String(rejection.reason)}</span>
        {action.origin === "tool" ? <span className="block text-xs">{t("project.action.agentReadsReason")}</span> : null}
      </Alert>
    </div>
  );
}
