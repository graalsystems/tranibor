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
  allowed: "admin.connectors.panel.allowed",
  approval: "admin.connectors.panel.approval",
  forbidden: "admin.connectors.panel.forbidden",
};
const POLICY_TONES = { allowed: "ok", approval: "waiting", forbidden: "neutral" } as const;

const policyOf = (operation: ConnectorOperation): Policy =>
  (POLICIES as readonly string[]).includes(operation.policy) ? (operation.policy as Policy) : "forbidden";

/**
 * The operations one need of an assistant uses, on the connector it is bound to (OR-1204-21). Whether a
 * conversation may call an operation is the organisation's rule for that connector's operation (allowed,
 * on approval, forbidden): an administrator sets it here with the connector's own panel (the API's
 * `updateConnectorOperation`, `tools:grant`), and the card says that the rule applies to every agent and
 * assistant that uses the connector. Anybody else reads the rules and is told who changes them.
 */
export function NeedOperations({
  org,
  need,
  names,
  connector,
  admin,
}: {
  org: string;
  need: string;
  /** The operations the need uses, as the manifest declares them. */
  names: string[];
  /** The connector the need is bound to, with its operations; undefined while it is being read. */
  connector: OrgConnector | undefined;
  admin: boolean;
}) {
  const { t } = useMessages();
  if (!connector || names.length === 0) return null;
  const served = new Map((connector.operations ?? []).map((o) => [o.name, o]));
  const used = names.map((name) => served.get(name)).filter((o): o is ConnectorOperation => Boolean(o));
  const missing = names.filter((name) => !served.has(name));
  return (
    <section aria-label={t("assistants.sources.operationsOf", { need })} className="space-y-2 border-l-2 border-line pl-3">
      <p className="text-xs text-ink-muted">
        {t("assistants.sources.operationsRule", { connector: connector.name })}{" "}
        <Link href={orgConnectorHref(connector.name)} className="underline" data-verbatim>
          {t("assistants.sources.openConnector", { connector: connector.name })}
        </Link>
      </p>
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
