// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { NetworkActivityCard } from "@/components/admin/network-activity";
import { NetworkCeilingCard } from "@/components/admin/network-ceiling";
import { McpGatewayCard } from "@/components/admin/mcp-gateway";
import { OutboundProxyCard } from "@/components/admin/outbound-proxy";
import { PlatformChangeBlock } from "@/components/egress/egress-modal";
import { EgressRulesTable } from "@/components/egress/egress-rules-table";
import {
  Alert,
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Heading,
} from "@/components/ui";
import { api } from "@/lib/api";
import { familyLabel, outsideCeiling } from "@/lib/egress";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { EgressRule, EgressVerdict } from "@/lib/types";

/**
 * The organisation's network, in one place (S44-04): what its agents may reach (ADR 0070), the hosts
 * Tranibor may call for it (S39-22, ADR 0066: who asked, who decided, what the platform must still
 * open; revoking closes a host from the next call), its outbound proxy (ADR 0087) and the network
 * activity. These cards were spread over the administration's overview, next to the session and the
 * tokens, and read as one confused block.
 */
export default function EgressPage() {
  const { org, me } = useSession();
  const { t } = useMessages();
  const orgAdmin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const client = useQueryClient();
  const overview = useQuery({
    queryKey: ["egress", org],
    queryFn: () => api.orgEgress(org),
  });
  const [error, setError] = useState<string | null>(null);
  const [changes, setChanges] = useState<EgressVerdict[] | null>(null);
  const data = overview.data;
  const canDecide = !!data?.can_decide;
  const refresh = () => client.invalidateQueries({ queryKey: ["egress", org] });
  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }
  /** Revokes each host, then says which ones the API refused (the confirmation shows it, open). */
  async function revokeAll(rules: EgressRule[]) {
    const refused: string[] = [];
    for (const rule of rules) {
      try {
        await api.revokeOrgEgressRule(org, rule.id);
      } catch (cause) {
        refused.push(
          `${rule.host}: ${cause instanceof Error ? cause.message : String(cause)}`,
        );
      }
    }
    await refresh();
    if (refused.length > 0) throw new Error(refused.join(" — "));
  }
  const outside = data ? outsideCeiling(data) : [];
  async function showChanges() {
    setError(null);
    try {
      const result = await api.checkOrgEgress(org, {
        targets: outside.map(({ rule, family }) => ({
          host: rule.host,
          port: rule.ports[0] ?? 443,
          used_by: [family],
        })),
        reason:
          "hosts allowed in this organisation that the platform's network does not open",
      });
      setChanges(result.verdicts);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }
  return (
    <div className="space-y-6">
      <NetworkCeilingCard org={org} canEdit={orgAdmin} />

      <section className="space-y-4" aria-labelledby="network-hosts">
        <Heading as="h2" size="lg" id="network-hosts">
          {t("admin.egress.hostsTitle")}
        </Heading>
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("admin.egress.hostsIntro", { org })}
        </p>
        {error && <ErrorNote>{error}</ErrorNote>}
        <ReadState lecture={overview} quoi={t("admin.egress.reading")} />

        {data && (
          <Card title={t("admin.egress.deployment")}>
            <dl
              className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]"
              data-testid="egress-deployment"
            >
              <dt className="text-ink-muted">{t("admin.egress.mode")}</dt>
              <dd>
                <Badge tone={data.mode === "enforce" ? "ok" : "warn"}>
                  {data.mode}
                </Badge>{" "}
                <span className="text-xs text-ink-muted">
                  {data.mode === "enforce"
                    ? t("admin.egress.modeEnforce")
                    : data.mode === "warn"
                      ? t("admin.egress.modeWarn")
                      : t("admin.egress.modeOff")}
                </span>
              </dd>
              {(["api", "workers", "runners"] as const).map((family) => (
                <FamilyLine
                  key={family}
                  family={family}
                  patterns={data.ceiling[family] ?? []}
                />
              ))}
            </dl>
            <p className="mt-2 text-xs text-ink-muted">
              {t("admin.egress.ceilingNote")}
            </p>
          </Card>
        )}

        {data && (
          <Card
            title={t("admin.egress.requests")}
            action={
              <span className="text-xs text-ink-muted">
                {t("admin.egress.waiting", { count: data.requests.length })}
              </span>
            }
          >
            {data.requests.length === 0 ? (
              <Empty title={t("admin.egress.noRequestTitle")}>
                {t("admin.egress.noRequest")}
              </Empty>
            ) : (
              <ul className="space-y-2" data-testid="egress-pending">
                {data.requests.map((rule) => (
                  <li
                    key={rule.id}
                    className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm first:border-t-0 first:pt-0"
                  >
                    <Link
                      href={`/admin/egress/${encodeURIComponent(rule.id)}`}
                      className="font-medium"
                      data-verbatim
                    >
                      {rule.host}
                    </Link>
                    <span className="text-xs text-ink-muted">
                      {who(rule, t)} · {rule.reason || rule.origin}
                    </span>
                    {canDecide ? (
                      <span className="flex gap-2">
                        <Button
                          size="sm"
                          tone="primary"
                          onClick={() =>
                            void act(() =>
                              api.approveOrgEgressRequest(org, rule.id),
                            )
                          }
                        >
                          {t("admin.egress.approve")}
                        </Button>
                        <Button
                          size="sm"
                          onClick={() =>
                            void act(() =>
                              api.refuseOrgEgressRequest(org, rule.id),
                            )
                          }
                        >
                          {t("admin.egress.refuse")}
                        </Button>
                      </span>
                    ) : (
                      <span className="text-xs text-ink-muted">
                        {t("admin.egress.adminDecides")}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}

        {data && (
          <Card
            title={t("admin.egress.rules")}
            action={
              <span className="text-xs text-ink-muted">
                {allowedCount(
                  data.rules.filter((r) => r.status === "allowed").length,
                  t,
                )}
              </span>
            }
          >
            <EgressRulesTable
              rules={data.rules}
              canDecide={canDecide}
              onRevoke={revokeAll}
            />
          </Card>
        )}

        {data && outside.length > 0 && (
          <Card title={t("admin.egress.mustOpen")}>
            <div
              className="space-y-3 text-sm"
              data-testid="egress-platform-list"
            >
              <Alert tone="warn">{t("admin.egress.mustOpenAlert")}</Alert>
              <ul className="list-disc pl-5">
                {outside.map(({ rule, family }) => (
                  <li key={`${rule.id}:${family}`}>
                    <span data-verbatim>{rule.host}</span>{" "}
                    <span className="text-ink-muted">
                      ({familyLabel(family)})
                    </span>
                  </li>
                ))}
              </ul>
              <Button size="sm" onClick={() => void showChanges()}>
                {t("admin.egress.showChange")}
              </Button>
              {changes?.map((v) => (
                <PlatformChangeBlock
                  key={`${v.host}:${v.used_by}`}
                  verdict={v}
                />
              ))}
            </div>
          </Card>
        )}
      </section>

      {orgAdmin && (
        <div className="grid gap-4 lg:grid-cols-2">
          <OutboundProxyCard org={org} canEdit={orgAdmin} />
          <NetworkActivityCard org={org} />
        </div>
      )}
      <McpGatewayCard org={org} canEdit={orgAdmin} />
    </div>
  );
}

function allowedCount(
  count: number,
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
): string {
  return t(
    count === 1 ? "admin.egress.allowedOne" : "admin.egress.allowedMany",
    { count },
  );
}

function who(
  rule: EgressRule,
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
): string {
  const by = rule.requested_by ?? t("admin.egress.someone");
  return rule.requested_at
    ? t("admin.egress.askedByWhen", {
        who: by,
        when: relative(rule.requested_at),
      })
    : t("admin.egress.askedBy", { who: by });
}

function FamilyLine({
  family,
  patterns,
}: {
  family: "api" | "workers" | "runners";
  patterns: string[];
}) {
  const { t } = useMessages();
  return (
    <>
      <dt className="text-ink-muted">
        {t("admin.egress.ceilingOf", { family: familyLabel(family) })}
      </dt>
      <dd data-testid={`ceiling-${family}`}>
        {patterns.length === 0 ? (
          <span className="text-ink-muted">
            {t("admin.egress.notDeclared")}
          </span>
        ) : (
          patterns.join(", ")
        )}
      </dd>
    </>
  );
}
