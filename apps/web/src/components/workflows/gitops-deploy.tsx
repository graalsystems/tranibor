// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Button, Input, Select } from "@/components/ui";
import type { ReadTransition } from "@/components/workflows/document";
import { operations } from "@/components/workflows/operations";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { WorkflowOperation } from "@/lib/types";

const EFFECT = "gitops.sync";
const GATE = "applications_healthy";
const APPROVERS = ["approver", "project_owner", "org_admin"] as const;

type Effect = { effect?: string; with?: { applications?: string[] } };

const syncOf = (read: ReadTransition): Effect | undefined =>
  ((read.action?.effects ?? []) as Effect[]).find((e) => e.effect === EFFECT);

const holdsGate = (read: ReadTransition): boolean =>
  (read.gates ?? []).some((g) => (typeof g === "string" ? g : g.name) === GATE);

/**
 * The operations that make a transition deploy through a GitOps provider such as Argo CD (ADR 0302): the
 * governed action with its approval, the guarantee that the applications run what was approved, how long it
 * waits, and a failure path when the transition has none.
 */
export function deployOperations(
  id: string,
  read: ReadTransition,
  applications: string[],
  approver: string,
  hours: number,
  failsTo: string,
): WorkflowOperation[] {
  const effect = applications.length > 0 ? { effect: EFFECT, with: { applications } } : { effect: EFFECT };
  return [
    operations.transitionField(id, "action", {
      kind: "delivery.deploy",
      title: "Deploy {{ work_item.key }}: {{ work_item.title }}",
      effects: [effect],
      approval: { approvers: [{ role: approver }] },
    }),
    ...(holdsGate(read) ? [] : [operations.addGate(id, GATE)]),
    operations.transitionField(id, "timeout_hours", hours),
    ...(read.on_fail
      ? []
      : [operations.transitionField(id, "on_fail", { to: read.from, max_attempts: 1, escalate_to: failsTo })]),
  ];
}

export function GitopsDeploy({
  id,
  read,
  states,
  apply,
}: {
  id: string;
  read: ReadTransition;
  states: string[];
  apply: (...ops: WorkflowOperation[]) => void;
}) {
  const { t } = useMessages();
  const sync = syncOf(read);
  const [applications, setApplications] = useState((sync?.with?.applications ?? []).join(", "));
  const [role, setRole] = useState<string>(read.action?.approval?.approvers?.[0]?.role ?? "approver");
  const [failsTo, setFailsTo] = useState("");
  const [hours, setHours] = useState(String(read.timeout_hours ?? 4));
  return (
    <details className="rounded border border-line px-3 py-2" open={sync !== undefined} data-testid="gitops-deploy">
      <summary className="cursor-pointer text-sm">{t("workflow.deploy.title")}</summary>
      <div className="mt-2 space-y-2">
        <p className="text-xs text-ink-muted">{t("workflow.deploy.explain")}</p>
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("workflow.deploy.applications")}</span>
          <Input value={applications} placeholder="billing-api" onChange={(e) => setApplications(e.target.value)} />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">{t("workflow.transition.approvedBy")}</span>
            <Select value={role} onChange={(e) => setRole(e.target.value)}>
              {APPROVERS.map((r) => (
                <option key={r} value={r}>
                  {t(`project.people.role.${r}One` as MessageKey)}
                </option>
              ))}
            </Select>
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">{t("workflow.deploy.waits")}</span>
            <Input type="number" min={1} value={hours} onChange={(e) => setHours(e.target.value)} />
          </label>
        </div>
        {read.on_fail ? null : (
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">{t("workflow.deploy.failsTo")}</span>
            <Select value={failsTo} onChange={(e) => setFailsTo(e.target.value)} data-testid="deploy-fails-to">
              <option value="">—</option>
              {states.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </Select>
          </label>
        )}
        <Button
          size="sm"
          disabled={!read.on_fail && !failsTo}
          onClick={() =>
            apply(
              ...deployOperations(
                id,
                read,
                [...new Set(applications.split(",").map((a) => a.trim()).filter(Boolean))],
                role,
                Math.max(1, Number(hours) || 4),
                failsTo,
              ),
            )
          }
        >
          {t("workflow.deploy.save")}
        </Button>
      </div>
    </details>
  );
}
