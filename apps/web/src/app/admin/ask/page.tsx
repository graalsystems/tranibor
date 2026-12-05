// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { grantName } from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { AskKnowledgeBase } from "@/lib/types";

/**
 * What Ask can read (S63-71): every knowledge base, the people who really read it (its reach and
 * its grants), and the switch that keeps Ask off it. Permissions are per base, never per document.
 */
export default function AskReachPage() {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const reach = useQuery({
    queryKey: ["ask-knowledge", org],
    queryFn: () => api.askKnowledge(org as string),
    enabled: Boolean(org),
  });
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  if (reach.error) return <ErrorNote>{t("askReach.adminOnly")}</ErrorNote>;
  const bases = reach.data?.bases ?? [];

  async function toggle(base: AskKnowledgeBase, next: boolean) {
    setError(null);
    try {
      await api.updateKnowledgeBase(org as string, base.slug, {
        hidden_from_ask: next,
      });
      await client.invalidateQueries({ queryKey: ["ask-knowledge", org] });
    } catch (cause) {
      setError(
        t("askReach.saveFailed", {
          reason:
            cause instanceof Error ? cause.message : t("admin.ask.refused"),
        }),
      );
    }
  }

  return (
    <Card title={t("askReach.title")}>
      <div className="space-y-4 text-sm" data-testid="ask-reach">
        <p>{t("askReach.intro")}</p>
        <p className="text-ink-muted" data-testid="ask-reach-warning">
          {t("askReach.warning")}
        </p>
        {reach.data ? (
          <p className="text-ink-muted">
            {t("askReach.limit", { n: reach.data.max_bases_per_search })}
          </p>
        ) : null}
        {error ? <ErrorNote>{error}</ErrorNote> : null}
        {bases.length === 0 && reach.data ? (
          <p className="text-ink-muted">{t("askReach.empty")}</p>
        ) : (
          <table className="w-full">
            <thead className="text-left text-xs text-ink-muted">
              <tr>
                <th className="py-1 font-normal">{t("askReach.base")}</th>
                <th className="py-1 font-normal">{t("askReach.audience")}</th>
                <th className="py-1 font-normal">{t("askReach.hidden")}</th>
              </tr>
            </thead>
            <tbody>
              {bases.map((base) => (
                <tr
                  key={base.slug}
                  className="border-t border-line align-top"
                  data-testid={`ask-reach-${base.slug}`}
                >
                  <td className="py-2 font-medium">{base.name}</td>
                  <td className="py-2 space-y-1">
                    {base.restricted ? (
                      <Badge tone="warn" dot={false}>
                        {t("askReach.audienceRestricted")}
                      </Badge>
                    ) : base.scope === "org" ? (
                      <div>{t("askReach.audienceOrg")}</div>
                    ) : null}
                    {!base.restricted && base.groups.length > 0 ? (
                      <div>
                        {t("askReach.audienceGroups", {
                          names: base.groups.join(", "),
                        })}
                      </div>
                    ) : null}
                    {!base.restricted && base.projects.length > 0 ? (
                      <div>
                        {t("askReach.audienceProjects", {
                          names: base.projects.join(", "),
                        })}
                      </div>
                    ) : null}
                    {base.grants.length > 0 ? (
                      <div>
                        {t("askReach.granted", {
                          names: base.grants
                            .map((g) => grantName(g))
                            .join(", "),
                        })}
                      </div>
                    ) : null}
                  </td>
                  <td className="py-2">
                    <input
                      type="checkbox"
                      aria-label={`${t("askReach.hidden")}: ${base.name}`}
                      checked={base.hidden_from_ask}
                      onChange={(event) =>
                        void toggle(base, event.target.checked)
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Card>
  );
}
