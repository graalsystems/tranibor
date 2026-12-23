// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Alert } from "@/components/ui";
import { api } from "@/lib/api";
import { someOf } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { EgressRule } from "@/lib/types";

/** The organisation's hosts, for whoever decides on them; empty for anyone else, and when they cannot be read. */
function useRules(org: string, enabled: boolean): EgressRule[] {
  const read = useQuery({
    queryKey: ["egress", org],
    queryFn: () => api.orgEgress(org),
    enabled: enabled && !!org,
    retry: false,
  });
  return read.data?.can_decide ? read.data.rules : [];
}

/**
 * Revokes the hosts these connectors leave behind, once they are gone. The list is read again first: a host
 * something else came to use in the meantime stays open. Says which ones could not be revoked.
 */
async function closeWhatIsLeft(
  org: string,
  rules: EgressRule[],
  t: (key: MessageKey, values?: Record<string, string>) => string,
) {
  const refused: string[] = [];
  let left = new Set<string>();
  try {
    const now = await api.orgEgress(org);
    left = new Set(now.rules.filter((r) => r.unused).map((r) => r.id));
  } catch (cause) {
    refused.push(String(cause instanceof Error ? cause.message : cause));
  }
  for (const rule of rules.filter((r) => left.has(r.id))) {
    try {
      await api.revokeOrgEgressRule(org, rule.id);
    } catch (cause) {
      refused.push(`${rule.host}: ${cause instanceof Error ? cause.message : String(cause)}`);
    }
  }
  if (refused.length > 0)
    throw new Error(t("admin.connectors.hosts.notClosed", { reasons: refused.join(" — ") }));
}

/**
 * The hosts only these connectors use (S39-22 opens them when a connector is added; nothing closed them when
 * it went): what to show in the confirmation that uninstalls, and what to do once the connectors are gone.
 */
export function useHostsLeftOpen(org: string, connectors: string[]) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [close, setClose] = useState(true);
  const rules = useRules(org, connectors.length > 0).filter(
    (rule) =>
      rule.sole_use &&
      rule.uses?.some((use) => use.kind === "connector" && connectors.includes(use.ref)),
  );
  const choice = rules.length > 0 && (
    <label className="mt-2 flex items-start gap-2" data-testid="close-hosts">
      <input
        type="checkbox"
        className="mt-1"
        checked={close}
        onChange={(event) => setClose(event.target.checked)}
      />
      <span>
        {t(rules.length === 1 ? "admin.connectors.hosts.closeOne" : "admin.connectors.hosts.closeMany", {
          hosts: someOf(rules.map((rule) => rule.host), 5),
        })}
      </span>
    </label>
  );
  async function afterwards() {
    if (!close || rules.length === 0) return;
    try {
      await closeWhatIsLeft(org, rules, t);
    } catch (cause) {
      // The connectors are gone all the same: without it, the refusal reads as if nothing had been done.
      throw new Error(`${t("admin.connectors.hosts.uninstalled")} ${cause instanceof Error ? cause.message : String(cause)}`);
    } finally {
      await client.invalidateQueries({ queryKey: ["egress", org] });
    }
  }
  return { choice, afterwards };
}

/** On the connector's page: the hosts that were opened for it and that it no longer uses (it moved). */
export function HostsItNoLongerUses({ org, name }: { org: string; name: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const rules = useRules(org, true).filter(
    (rule) => rule.unused && rule.origin === `org-connector:${name}`,
  );
  if (rules.length === 0) return null;
  const hosts = someOf(rules.map((rule) => rule.host), 5);
  return (
    <div data-testid="hosts-no-longer-used">
      <Alert tone="warn">
        <p>
          {t(rules.length === 1 ? "admin.connectors.hosts.leftOne" : "admin.connectors.hosts.leftMany", { hosts })}{" "}
          <Link href="/admin/egress" className="underline">
            {t("admin.connectors.hosts.seeAll")}
          </Link>
        </p>
        <div className="mt-2">
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t(
              rules.length === 1 ? "admin.egress.revokeConfirmOne" : "admin.egress.revokeConfirmMany",
              rules.length === 1 ? { host: rules[0]!.host } : { count: rules.length },
            )}
            confirmer={t("admin.egress.revoke")}
            action={async () => {
              try {
                await closeWhatIsLeft(org, rules, t);
              } finally {
                await client.invalidateQueries({ queryKey: ["egress", org] });
              }
            }}
          >
            {t("admin.egress.revoke")}
          </ConfirmedGesture>
        </div>
      </Alert>
    </div>
  );
}
