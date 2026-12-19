// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { installationHref } from "@/components/assistants/installations-list";
import { OrgAutomationsCard, useAutomations } from "@/components/admin/automations";
import { AskSourcesAdmin } from "@/components/ask-sources-admin";
import { AutomationGrantsAdmin } from "@/components/automation-grants-admin";
import { Badge, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { grantName } from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { AskKnowledgeBase } from "@/lib/types";

/**
 * What Ask can read (S63-71): every knowledge base, the people who really read it (its reach and
 * its grants), and the switch that keeps Ask off it. Permissions are per base, never per document.
 * S63-89: the page says each base's searched state as the API reads it (`searched_by_ask`); an Ask
 * that does not reach the person's bases is said so, with a link to its readiness, instead of the
 * claim that every base is searched. S102-10: whether members' recipes may call their connectors (`automations`) sits
 * above the reads granted to their automations, which take effect only while it is on.
 */
export default function AskReachPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const automations = useAutomations(org);
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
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
  // A base not hidden that Ask still does not search: the installed Ask does not read the bases.
  const unreached = bases.some(
    (base) => !base.hidden_from_ask && !base.searched_by_ask,
  );
  const installation = reach.data?.ask_installation ?? null;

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
    <div className="space-y-6">
    <Card title={t("askReach.title")}>
      <div className="space-y-4 text-sm" data-testid="ask-reach">
        {unreached ? (
          <div className="space-y-1" data-testid="ask-reach-not-searched">
            <p className="font-medium">
              {installation
                ? t("askReach.notSearched")
                : t("askReach.notInstalled")}
            </p>
            {installation ? (
              <Link className="underline" href={installationHref(installation)}>
                {t("askReach.openReadiness")}
              </Link>
            ) : null}
          </div>
        ) : (
          <p>{t("askReach.intro")}</p>
        )}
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
                <th className="py-1 font-normal">{t("askReach.searched")}</th>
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
                  <td className="py-2" data-testid="ask-reach-searched">
                    {base.searched_by_ask ? (
                      <Badge tone="ok" dot={false}>
                        {t("askReach.searchedYes")}
                      </Badge>
                    ) : (
                      <Badge tone="warn" dot={false}>
                        {base.hidden_from_ask
                          ? t("askReach.searchedHidden")
                          : t("askReach.searchedNo")}
                      </Badge>
                    )}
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
    <Card title={t("admin.askSources.title")}>
      <AskSourcesAdmin org={org} />
    </Card>
    <OrgAutomationsCard org={org} canEdit={orgAdmin} />
    <Card title={t("admin.automationGrants.title")}>
      <AutomationGrantsAdmin org={org} automations={automations} />
    </Card>
    </div>
  );
}
