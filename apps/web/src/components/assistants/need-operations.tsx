// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { OperationsPanel, POLICIES, type Policy } from "@/components/connectors/operations-panel";
import { Badge } from "@/components/ui";
import { orgConnectorHref } from "@/lib/connector-link";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { isOutpostWrite } from "@/lib/outposts";
import type { ConnectorOperation, OrgConnector } from "@/lib/types";

const POLICY_LABELS: Record<Policy, MessageKey> = {
  allowed: "admin.connectors.policy.allowed",
  after_person: "admin.connectors.policy.afterPerson",
  approval: "admin.connectors.policy.approval",
  forbidden: "admin.connectors.policy.forbidden",
};
const POLICY_TONES = { allowed: "ok", after_person: "waiting", approval: "waiting", forbidden: "neutral" } as const;

const policyOf = (operation: ConnectorOperation): Policy =>
  (POLICIES as readonly string[]).includes(operation.policy) ? (operation.policy as Policy) : "forbidden";

/**
 * The operations one need of an assistant uses, on the connector it is bound to (OR-1204-21). Whether a
 * conversation may call an operation is the organisation's rule for that connector's operation (allowed,
 * on approval, forbidden): an administrator sets it here with the connector's own panel (the API's
 * `updateConnectorOperation`, `tools:grant`), and the card says that the rule applies to every agent and
 * assistant that uses the connector. Anybody else reads the rules and is told who changes them.
 *
 * Beside the connector's rule, those who bind the assistant's needs narrow what THIS assistant calls
 * (OR-1210, ADR 0281): a box per operation, "used by this assistant", unticked to switch it off here only
 * (`setAssistantNeedOperations`). An operation the connector forbids or does not serve has its box disabled:
 * ticking never opens what the connector's rule closes.
 */
export function NeedOperations({
  org,
  need,
  names,
  connector,
  admin,
  disabled = [],
  onNarrow,
}: {
  org: string;
  need: string;
  /** The operations the need uses, as the manifest declares them. */
  names: string[];
  /** The connector the need is bound to, with its operations; undefined while it is being read. */
  connector: OrgConnector | undefined;
  admin: boolean;
  /** The operations switched off for this assistant. */
  disabled?: string[];
  /** Saves the whole list of what is off for this assistant; absent, the boxes are not offered. */
  onNarrow?: (disabled: string[]) => void;
}) {
  const { t } = useMessages();
  if (!connector || names.length === 0) return null;
  const served = new Map((connector.operations ?? []).map((o) => [o.name, o]));
  const used = names.map((name) => served.get(name)).filter((o): o is ConnectorOperation => Boolean(o));
  const missing = names.filter((name) => !served.has(name));
  const off = new Set(disabled);
  return (
    <section aria-label={t("assistants.sources.operationsOf", { need })} className="space-y-2 border-l-2 border-line pl-3">
      <p className="text-xs text-ink-muted">
        {t("assistants.sources.operationsRule", { connector: connector.name })}{" "}
        <Link href={orgConnectorHref(connector.name)} className="underline" data-verbatim>
          {t("assistants.sources.openConnector", { connector: connector.name })}
        </Link>
      </p>
      {onNarrow && (
        <div role="group" aria-label={t("assistants.sources.usedTitle")} className="space-y-1">
          <p className="text-sm font-medium">{t("assistants.sources.usedTitle")}</p>
          <p className="text-xs text-ink-muted">{t("assistants.sources.usedIntro")}</p>
          <ul className="space-y-0.5 text-sm">
            {names.map((name) => {
              const operation = served.get(name);
              // The connector's rule wins: what it forbids or does not serve is never ticked here.
              const closed = !operation || policyOf(operation) === "forbidden";
              return (
                <li key={name} className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-1">
                    <input
                      type="checkbox"
                      aria-label={t("assistants.sources.usedBy", { operation: name })}
                      checked={!closed && !off.has(name)}
                      disabled={closed}
                      onChange={(e) =>
                        onNarrow(
                          e.target.checked
                            ? disabled.filter((other) => other !== name)
                            : names.filter((other) => off.has(other) || other === name),
                        )
                      }
                    />
                    <code className="font-mono text-xs">{name}</code>
                  </label>
                  {operation && closed && (
                    <span className="text-xs text-ink-muted">{t("assistants.sources.forbiddenByConnector")}</span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {used.length > 0 &&
        (admin ? (
          <OperationsPanel
            org={org}
            connector={connector.name}
            operations={used}
            atOutpost={(operation) => isOutpostWrite(connector, operation)}
          />
        ) : (
          <>
            <ul className="space-y-0.5 text-sm">
              {used.map((o) => (
                <li key={o.name} className="flex flex-wrap items-center gap-2">
                  <code className="font-mono text-xs">{o.name}</code>
                  <Badge tone={o.access === "write" ? "waiting" : "info"}>{o.access}</Badge>
                  <Badge tone={POLICY_TONES[policyOf(o)]}>{t(POLICY_LABELS[policyOf(o)])}</Badge>
                  {off.has(o.name) && <Badge tone="neutral">{t("assistants.sources.offHere")}</Badge>}
                </li>
              ))}
            </ul>
            <p className="text-xs text-ink-muted">{t("assistants.sources.adminDecides")}</p>
          </>
        ))}
      {missing.length > 0 && (
        <p className="text-xs text-ink-muted">
          {t("assistants.sources.notServed", { connector: connector.name, operations: missing.join(", ") })}
        </p>
      )}
    </section>
  );
}
