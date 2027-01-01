// SPDX-License-Identifier: Apache-2.0
"use client";

import { GroupPicker, ProjectGroupsPicker } from "@/components/pickers/directory";
import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import { ApprovalCondition, ConditionEditor } from "@/components/connectors/approval-condition";
import {
  Classification,
  EffectBadges,
  HeldDefinitionReview,
  suggestedPolicy,
} from "@/components/connectors/operation-review";
import { OperationStatements, type StatementRefusal } from "@/components/outposts/operation-statements";
import { OperationDataClass } from "@/components/connectors/connector-data-class";
import { Badge, Button, ErrorNote, Input, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { deliveryOf, deliveryPatch, statementRefusals, type DeliveryDraft } from "@/lib/outposts";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { ConnectorOperation, OperationPatch } from "@/lib/types";

export const POLICIES = ["allowed", "after_person", "approval", "forbidden"] as const;
export type Policy = (typeof POLICIES)[number];
const LABEL: Record<Policy, MessageKey> = {
  allowed: "admin.connectors.policy.allowed",
  after_person: "admin.connectors.policy.afterPerson",
  approval: "admin.connectors.policy.approval",
  forbidden: "admin.connectors.policy.forbidden",
};
/** From the loosest to the strictest: moving to a lower rank loosens, and is confirmed (S23-07). */
const STRICTNESS: Record<Policy, number> = { allowed: 0, after_person: 1, approval: 2, forbidden: 3 };
const WHAT_IT_ALLOWS: Record<Policy, MessageKey> = {
  allowed: "admin.connectors.allows.allowed",
  after_person: "admin.connectors.allows.afterPerson",
  approval: "admin.connectors.allows.approval",
  forbidden: "admin.connectors.allows.forbidden",
};
const TONE = { allowed: "ok", after_person: "warn", approval: "warn", forbidden: "danger" } as const;

const policyOf = (operation: ConnectorOperation): Policy =>
  (POLICIES as readonly string[]).includes(operation.policy) ? (operation.policy as Policy) : "forbidden";

/** An operation whose groups, approver or result cap differ from the defaults: its row says so. */
export function isCustomised(operation: ConnectorOperation): boolean {
  return (operation.groups ?? []).length > 0 || Boolean(operation.approver_group) || operation.result_max_bytes != null;
}

/** How many operations sit at each policy, for the summary that also filters. */
export function countByPolicy(operations: ConnectorOperation[]): Record<Policy, number> {
  const counts: Record<Policy, number> = { allowed: 0, after_person: 0, approval: 0, forbidden: 0 };
  for (const operation of operations) counts[policyOf(operation)] += 1;
  return counts;
}

export type OperationFilter = { policy: Policy | "all"; access: "all" | "read" | "write"; text: string };
export const ALL_OPERATIONS: OperationFilter = { policy: "all", access: "all", text: "" };

export function filterOperations(operations: ConnectorOperation[], filter: OperationFilter): ConnectorOperation[] {
  const needle = filter.text.trim().toLowerCase();
  return operations.filter(
    (operation) =>
      (filter.policy === "all" || policyOf(operation) === filter.policy) &&
      (filter.access === "all" || operation.access === filter.access) &&
      (!needle || `${operation.name} ${operation.description ?? ""}`.toLowerCase().includes(needle)),
  );
}

/** A one-line summary of a connector's tools: "45 tools · 3 allowed · 2 on approval". */
export function operationsSummary(
  operations: ConnectorOperation[],
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
  kind: "tools" | "operations" = "tools",
): string {
  const counts = countByPolicy(operations);
  const parts = [
    t(kind === "tools" ? "admin.connectors.panel.toolCount" : "admin.connectors.panel.operationCount", {
      count: operations.length,
    }),
  ];
  if (counts.allowed) parts.push(t("admin.connectors.panel.allowedCount", { count: counts.allowed }));
  if (counts.after_person) parts.push(t("admin.connectors.panel.afterPersonCount", { count: counts.after_person }));
  if (counts.approval) parts.push(t("admin.connectors.panel.approvalCount", { count: counts.approval }));
  if (counts.allowed + counts.after_person + counts.approval === 0 && operations.length > 0) parts.push(t("admin.connectors.panel.allClosed"));
  return parts.join(" · ");
}

/**
 * The tools of an installed connector (ADR 0034): a summary that filters by policy, a search, one
 * three-state control per tool, its groups, approver and result cap folded under "Settings", and
 * a policy set for several tools at once. Every new tool is born forbidden; loosening is confirmed.
 */
export function OperationsPanel({
  org,
  connector,
  operations,
  atOutpost = () => false,
}: {
  org: string;
  connector: string;
  operations: ConnectorOperation[];
  /** A write at an outpost carries its delivery statements (ADR 0149): it is set one by one. */
  atOutpost?: (operation: ConnectorOperation) => boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [filter, setFilter] = useState<OperationFilter>(ALL_OPERATIONS);
  const [selected, setSelected] = useState<string[]>([]);
  const [bulk, setBulk] = useState<{ policy: Policy; names: string[]; why: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const counts = countByPolicy(operations);
  const shown = filterOperations(operations, filter);
  const byName = new Map(operations.map((o) => [o.name, o]));
  const forbiddenReads = operations.filter((o) => o.access !== "write" && policyOf(o) === "forbidden" && !atOutpost(o));
  const forbiddenWrites = operations.filter((o) => o.access === "write" && policyOf(o) === "forbidden" && !atOutpost(o));
  const chosen = selected.map((name) => byName.get(name)).filter((o): o is ConnectorOperation => Boolean(o));

  async function apply(policy: Policy, names: string[]) {
    setError(null);
    const failed: string[] = [];
    for (const name of names) {
      try {
        await api.updateConnectorOperation(org, connector, name, { policy });
      } catch (cause) {
        failed.push(`${name}: ${cause instanceof Error ? cause.message : t("admin.connectors.panel.refused")}`);
      }
    }
    await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    setSelected([]);
    if (failed.length) throw new Error(failed.join("; "));
  }

  function ask(policy: Policy, list: ConnectorOperation[], why: string) {
    // `why` is already a sentence of the catalogue: "the 3 reads", "the 2 selected tools".
    const names = list.filter((o) => !atOutpost(o) && policyOf(o) !== policy).map((o) => o.name);
    if (names.length === 0) return;
    // Tightening applies at once; loosening opens tools to agents: say so first.
    if (names.every((name) => STRICTNESS[policy] >= STRICTNESS[policyOf(byName.get(name)!)])) {
      void apply(policy, names).catch((cause: unknown) =>
        setError(cause instanceof Error ? cause.message : t("admin.connectors.panel.refused")),
      );
    } else setBulk({ policy, names, why });
  }

  const chip = (value: Policy | "all", label: string, count: number) => (
    <button
      key={value}
      type="button"
      aria-pressed={filter.policy === value}
      onClick={() => setFilter({ ...filter, policy: value })}
      className={`rounded-pill border px-3 py-1 text-xs ${
        filter.policy === value ? "border-primary-line bg-primary-subtle text-ink" : "border-line text-ink-muted"
      }`}
    >
      {label} <span className="tabular-nums">{count}</span>
    </button>
  );

  return (
    <section
      className="space-y-3"
      aria-label={t("admin.connectors.panel.toolsOf", { name: connector })}
      data-testid={`operations-${connector}`}
    >
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("admin.connectors.panel.byPolicy")}>
        {chip("all", t("admin.connectors.panel.all"), operations.length)}
        {chip("allowed", t("admin.connectors.panel.allowed"), counts.allowed)}
        {chip("after_person", t("admin.connectors.panel.afterPerson"), counts.after_person)}
        {chip("approval", t("admin.connectors.panel.onApproval"), counts.approval)}
        {chip("forbidden", t("admin.connectors.panel.forbidden"), counts.forbidden)}
        <span className="mx-1 h-4 w-px bg-line" aria-hidden />
        <div role="group" aria-label={t("admin.connectors.panel.byAccess")} className="flex gap-1">
          {(["all", "read", "write"] as const).map((access) => (
            <button
              key={access}
              type="button"
              aria-pressed={filter.access === access}
              onClick={() => setFilter({ ...filter, access })}
              className={`rounded border px-2 py-0.5 text-xs ${
                filter.access === access ? "border-primary text-ink" : "border-line text-ink-muted"
              }`}
            >
              {t(
                access === "all"
                  ? "admin.connectors.panel.readsAndWrites"
                  : access === "read"
                    ? "admin.connectors.panel.reads"
                    : "admin.connectors.panel.writes",
              )}
            </button>
          ))}
        </div>
        <Input
          className="ml-auto w-48"
          aria-label={t("admin.connectors.panel.searchOf", { name: connector })}
          placeholder={t("admin.connectors.panel.search")}
          value={filter.text}
          onChange={(event) => setFilter({ ...filter, text: event.target.value })}
        />
      </div>
      {(forbiddenReads.length > 0 || forbiddenWrites.length > 0) && counts.allowed + counts.after_person + counts.approval === 0 && (
        <p className="text-xs text-ink-muted" data-testid={`suggestion-${connector}`}>
          {t("admin.connectors.panel.allBornClosed")}{" "}
          {forbiddenReads.length > 0 && (
            <button
              type="button"
              className="underline"
              onClick={() =>
                ask("allowed", forbiddenReads, t("admin.connectors.panel.theReads", { count: forbiddenReads.length }))
              }
            >
              {t("admin.connectors.panel.allowReads", { count: forbiddenReads.length })}
            </button>
          )}
          {forbiddenReads.length > 0 && forbiddenWrites.length > 0 && " · "}
          {forbiddenWrites.length > 0 && (
            <button
              type="button"
              className="underline"
              onClick={() =>
                ask("approval", forbiddenWrites, t("admin.connectors.panel.theWrites", { count: forbiddenWrites.length }))
              }
            >
              {t("admin.connectors.panel.writesOnApproval", { count: forbiddenWrites.length })}
            </button>
          )}
        </p>
      )}
      {chosen.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-2 rounded border border-line bg-surface px-3 py-2 text-sm"
          role="toolbar"
          aria-label={t("admin.connectors.panel.selectedTools")}
        >
          <span>{t("admin.connectors.panel.selected", { count: chosen.length })}</span>
          {POLICIES.map((policy) => (
            <Button
              key={policy}
              size="sm"
              onClick={() => ask(policy, chosen, t("admin.connectors.panel.theSelected", { count: chosen.length }))}
            >
              {t(
                policy === "allowed"
                  ? "admin.connectors.panel.allow"
                  : policy === "after_person"
                    ? "admin.connectors.panel.putAfterPerson"
                    : policy === "approval"
                      ? "admin.connectors.panel.putOnApproval"
                      : "admin.connectors.panel.forbid",
              )}
            </Button>
          ))}
          <Button size="sm" onClick={() => setSelected([])}>
            {t("admin.connectors.panel.clear")}
          </Button>
          {chosen.some(atOutpost) && (
            <span className="text-xs text-ink-muted">{t("admin.connectors.panel.outpostOwnRow")}</span>
          )}
        </div>
      )}
      {bulk && (
        <div className="max-w-xl">
          <Confirmation
            ton="primary"
            question={t("admin.connectors.panel.bulkQuestion", {
              what: bulk.why,
              policy: t(LABEL[bulk.policy]),
              allows: t(WHAT_IT_ALLOWS[bulk.policy]),
            })}
            confirmer={t("admin.connectors.panel.bulkConfirm", {
              count: bulk.names.length,
              policy: t(LABEL[bulk.policy]),
            })}
            action={() => apply(bulk.policy, bulk.names)}
            onDone={() => setBulk(null)}
            onAnnuler={() => setBulk(null)}
          />
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {shown.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("admin.connectors.panel.noMatch")}</p>
      ) : (
        <ul className="divide-y divide-line rounded border border-line">
          {shown.map((operation) => (
            <OperationRow
              key={operation.name}
              org={org}
              connector={connector}
              operation={operation}
              atOutpost={atOutpost(operation)}
              selected={selected.includes(operation.name)}
              onSelect={(on) =>
                setSelected(on ? [...selected, operation.name] : selected.filter((name) => name !== operation.name))
              }
            />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Allowed, approval, forbidden: one control, a radio group named after the tool. */
export function PolicyControl({
  name,
  value,
  onChoose,
}: {
  name: string;
  value: Policy;
  onChoose: (policy: Policy) => void;
}) {
  const group = useId();
  const { t } = useMessages();
  return (
    <div
      role="radiogroup"
      aria-label={t("admin.connectors.policyOf", { name })} className="inline-flex overflow-hidden rounded border border-line">
      {POLICIES.map((policy) => (
        <label
          key={policy}
          className={`cursor-pointer px-2 py-1 text-xs ${
            value === policy
              ? policy === "allowed"
                ? "bg-ok/15 font-medium text-ink"
                : policy === "approval" || policy === "after_person"
                  ? "bg-waiting-soft font-medium text-waiting-ink"
                  : "bg-danger/15 font-medium text-ink"
              : "text-ink-muted"
          }`}
        >
          <input
            type="radio"
            className="sr-only"
            name={group}
            value={policy}
            checked={value === policy}
            onChange={() => onChoose(policy)}
          />
          {t(LABEL[policy])}
        </label>
      ))}
    </div>
  );
}

function OperationRow({
  org,
  connector,
  operation,
  atOutpost,
  selected,
  onSelect,
}: {
  org: string;
  connector: string;
  operation: ConnectorOperation;
  atOutpost: boolean;
  selected: boolean;
  onSelect: (on: boolean) => void;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loosen, setLoosen] = useState<Policy | null>(null);
  const stored = deliveryOf(operation);
  const [draft, setDraft] = useState<DeliveryDraft>(stored);
  const [refused, setRefused] = useState<StatementRefusal | null>(null);
  const statements = deliveryPatch(operation, draft);
  const current = policyOf(operation);

  /** A refusal that names a statement is shown on the statements; `withDetail` false when another place shows the sentence. */
  function heard(cause: unknown, withDetail: boolean): boolean {
    const fields = atOutpost ? statementRefusals(cause) : {};
    if (Object.keys(fields).length === 0) return false;
    setRefused({ detail: withDetail && cause instanceof Error ? cause.message : null, fields });
    setOpen(true);
    return true;
  }
  async function change(body: OperationPatch) {
    setError(null);
    setRefused(null);
    try {
      await api.updateConnectorOperation(org, connector, operation.name, body);
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    } catch (cause) {
      if (!heard(cause, true)) setError(cause instanceof Error ? cause.message : t("admin.connectors.panel.refused"));
    }
  }
  const details = `settings-${connector}-${operation.name}`;
  return (
    <li className="px-3 py-2" data-testid={`operation-${operation.name}`}>
      <div className="flex flex-wrap items-center gap-3">
        <input
          type="checkbox"
          aria-label={t("admin.connectors.panel.select", { name: operation.name })}
          checked={selected}
          onChange={(event) => onSelect(event.target.checked)}
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <code className="text-sm">{operation.name}</code>
            <Badge tone={operation.access === "write" ? "warn" : "neutral"}>{operation.access}</Badge>
            <EffectBadges name={operation.name} effects={operation.effects} />
            {operation.pending_definition && (
              <Badge tone="danger" data-testid={`drifted-${operation.name}`}>
                {t("admin.connectors.drift.badge")}
              </Badge>
            )}
            {operation.approval_when && (
              <Badge tone="waiting" data-testid={`conditional-${operation.name}`}>
                {t("admin.connectors.condition.badge")}
              </Badge>
            )}
            {operation.timeout_s != null && (
              <Badge tone="neutral" data-testid={`timeout-${operation.name}`} title={t("admin.connectors.timeout.title")}>
                {t("admin.connectors.timeout.badge", { seconds: operation.timeout_s })}
              </Badge>
            )}
            {isCustomised(operation) && (
              <Badge tone="accent" data-testid={`customised-${operation.name}`}>
                {t("admin.connectors.panel.customised")}
              </Badge>
            )}
          </div>
          {operation.description && (
            <p className={`text-xs text-ink-muted ${open ? "" : "line-clamp-1"}`} data-verbatim title={operation.description}>
              {operation.description}
            </p>
          )}
        </div>
        <PolicyControl
          name={operation.name}
          value={loosen ?? current}
          onChoose={(policy) => {
            if (STRICTNESS[policy] < STRICTNESS[current]) setLoosen(policy);
            else {
              setLoosen(null);
              void change({ policy });
            }
          }}
        />
        <span className="sr-only">
          <Badge tone={TONE[current]}>{current}</Badge>
        </span>
        <button
          type="button"
          className={buttonClasses("secondary", "sm")}
          aria-expanded={open}
          aria-controls={details}
          aria-label={t("admin.connectors.panel.settingsOf", { name: operation.name })}
          onClick={() => setOpen(!open)}
        >
          {t(open ? "admin.connectors.panel.hideSettings" : "admin.connectors.panel.settings")}
        </button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      <HeldDefinitionReview operation={operation} onAccept={change} />
      {loosen && (
        <div className="mt-2 max-w-sm">
          <Confirmation
            ton="primary"
            question={
              t("admin.connectors.loosen", {
                name: operation.name,
                policy: t(LABEL[loosen]),
                allows: t(WHAT_IT_ALLOWS[loosen]),
              }) +
              // ADR 0253 §5: a write that is destructive, external or exports data is suggested on approval.
              (loosen === "allowed" && suggestedPolicy(operation) === "approval"
                ? ` ${t("admin.connectors.suggestApproval")}`
                : "")
            }
            confirmer={t("admin.connectors.setPolicy", { policy: t(LABEL[loosen]) })}
            action={async () => {
              setRefused(null);
              try {
                // A write at an outpost opens with the statements drafted for it, in the same request.
                await api.updateConnectorOperation(org, connector, operation.name, { policy: loosen, ...statements });
              } catch (cause) {
                heard(cause, false);
                throw cause;
              }
              await client.invalidateQueries({ queryKey: ["org-connectors", org] });
            }}
            onDone={() => setLoosen(null)}
            onAnnuler={() => setLoosen(null)}
          />
        </div>
      )}
      {(open || atOutpost) && (
        <div id={details} className="mt-3 grid gap-3 pl-7 sm:grid-cols-3">
          {open && <OperationSettings org={org} connector={connector} operation={operation} onChange={change} />}
          {atOutpost && (
            <div className="sm:col-span-3">
              <OperationStatements
                id={`delivery-${connector}-${operation.name}`}
                operation={operation}
                draft={draft}
                stored={stored}
                refused={refused}
                onChange={setDraft}
                onSave={() => void change(statements)}
              />
            </div>
          )}
        </div>
      )}
    </li>
  );
}

/**
 * Its classification (ADR 0253), its approval condition (ADR 0250), groups, approver and result cap: what a
 * tool rarely needs, folded under its "Settings".
 */
function OperationSettings({
  org,
  connector,
  operation,
  onChange,
}: {
  org: string;
  connector: string;
  operation: ConnectorOperation;
  onChange: (body: OperationPatch) => Promise<void>;
}) {
  const { t } = useMessages();
  const [groups, setGroups] = useState(operation.groups ?? []);
  const [approvers, setApprovers] = useState(operation.approver_group ?? "");
  const [cap, setCap] = useState(operation.result_max_bytes?.toString() ?? "");
  return (
    <>
      <Classification connector={connector} operation={operation} onChange={onChange} />
      <OperationDataClass org={org} connector={connector} operation={operation} />
      <div className="space-y-2 sm:col-span-3">
        {operation.approval_when && (
          <ApprovalCondition
            level="organisation"
            condition={operation.approval_when}
            testId={`condition-${connector}-${operation.name}`}
          />
        )}
        {policyOf(operation) === "allowed" || policyOf(operation) === "after_person" ? (
          <ConditionEditor
            id={`condition-editor-${connector}-${operation.name}`}
            name={operation.name}
            current={operation.approval_when}
            declared={Object.keys((operation.input_schema?.properties as Record<string, unknown> | undefined) ?? {})}
            onSave={(condition) => onChange({ approval_when: condition })}
          />
        ) : (
          <p className="text-xs text-ink-muted">{t("admin.connectors.condition.onlyAllowed")}</p>
        )}
      </div>
      <form
        className="space-y-1"
        onSubmit={(event) => {
          event.preventDefault();
          void onChange({ groups });
        }}
      >
        <label className="block text-xs text-ink-muted" htmlFor={`groupes-${connector}-${operation.name}`}>
          {t("admin.connectors.groupsOf", { name: operation.name })}
        </label>
        <div className="flex gap-2">
          <ProjectGroupsPicker
            org={org}
            className="flex-1"
            id={`groupes-${connector}-${operation.name}`}
            placeholder={t("admin.connectors.everyProject")}
            value={groups}
            onChange={setGroups}
          />
          <Button size="sm" type="submit" disabled={groups.join(",") === (operation.groups ?? []).join(",")}>
            {t("admin.connectors.panel.set")}
          </Button>
        </div>
      </form>
      {operation.access === "write" ? (
        <form
          className="space-y-1"
          onSubmit={(event) => {
            event.preventDefault();
            // Empty clears it: the project's owners decide again.
            void onChange({ approver_group: approvers.trim() || null });
          }}
        >
          <label className="block text-xs text-ink-muted" htmlFor={`approbateurs-${connector}-${operation.name}`}>
            {t("admin.connectors.approverOf", { name: operation.name })}
          </label>
          <div className="flex gap-2">
            <GroupPicker
              org={org}
              className="flex-1"
              id={`approbateurs-${connector}-${operation.name}`}
              placeholder={t("admin.connectors.projectOwners")}
              value={approvers}
              onChange={setApprovers}
            />
            <Button size="sm" type="submit" disabled={approvers.trim() === (operation.approver_group ?? "")}>
              {t("admin.connectors.panel.set")}
            </Button>
          </div>
        </form>
      ) : (
        <p className="self-end text-xs text-ink-muted">{t("admin.connectors.readNoApproval")}</p>
      )}
      <ResultCap
        id={`cap-${connector}-${operation.name}`}
        operation={operation.name}
        value={cap}
        stored={operation.result_max_bytes ?? null}
        onChange={setCap}
        onSubmit={(bytes) => void onChange({ result_max_bytes: bytes })}
      />
    </>
  );
}

/** The least a cap may be; the platform's ceiling is the API's to enforce, with its reason (S40-17). */
export const MIN_RESULT_CAP = 1024;

/**
 * How much of one result of an operation the agent reads, in bytes (S40-17b). Empty returns it to the
 * platform's default; below 1024 is not sent.
 */
export function ResultCap({
  id,
  operation,
  value,
  stored,
  onChange,
  onSubmit,
}: {
  id: string;
  operation: string;
  value: string;
  stored: number | null;
  onChange: (value: string) => void;
  onSubmit: (bytes: number | null) => void;
}) {
  const { t } = useMessages();
  const text = value.trim();
  const bytes = text === "" ? null : Number(text);
  const valid = bytes === null || (Number.isInteger(bytes) && bytes >= MIN_RESULT_CAP);
  return (
    <form
      className="space-y-1"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSubmit(bytes);
      }}
    >
      <label className="block text-xs text-ink-muted" htmlFor={id}>
        {t("admin.connectors.resultCapOf", { name: operation })}
      </label>
      <div className="flex gap-2">
        <Input
          id={id}
          inputMode="numeric"
          placeholder={t("admin.connectors.platformDefault")}
          aria-invalid={!valid}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
        <Button size="sm" type="submit" disabled={!valid || bytes === stored}>
          {t("admin.connectors.panel.set")}
        </Button>
      </div>
      {!valid && (
        <span className="text-xs text-ink-muted">{t("admin.connectors.atLeastBytes", { min: MIN_RESULT_CAP })}</span>
      )}
    </form>
  );
}
