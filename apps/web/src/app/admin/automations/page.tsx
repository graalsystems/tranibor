// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgAutomationsCard, useAutomations } from "@/components/admin/automations";
import { PersonReadsCard } from "@/components/admin/automations-person-reads";
import { ScheduledAutomationsCard } from "@/components/admin/automations-scheduled";
import { ToolOffersAdmin } from "@/components/admin/tool-offers";
import { AutomationGrantsAdmin } from "@/components/automation-grants-admin";
import { Card, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The organisation's automations (ADR 0334, ADR 0356): how one reaches a connector, whether members' recipes may
 * call connectors at all (`automations`, S102-10), the two ways to a connector (in the member's name, opened on
 * `/admin/ask`; in the connector's own identity, granted here, S102-09), every scheduled automation with its
 * suspension (S108-07), and the tools members offer to groups, which an organisation administrator approves
 * (S102-11, ADR 0338 §1).
 */
export default function AdminAutomationsPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const automations = useAutomations(org);
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  return (
    <div className="space-y-6">
      <Card title={t("admin.automationsPage.reachTitle")}>
        <div className="space-y-2 text-sm" data-testid="automations-reach">
          <ul className="list-disc space-y-1 pl-5">
            <li>{t("admin.automationsPage.reachPerson")}</li>
            <li>{t("admin.automationsPage.reachConnector")}</li>
          </ul>
          {automations === "off" ? (
            <p role="status" className="font-medium text-waiting-ink">
              {t("admin.automationsPage.off")}
            </p>
          ) : null}
        </div>
      </Card>
      <OrgAutomationsCard org={org} canEdit={orgAdmin} />
      <PersonReadsCard org={org} />
      <Card title={t("admin.automationGrants.title")}>
        <AutomationGrantsAdmin org={org} automations={automations} />
      </Card>
      <ScheduledAutomationsCard org={org} automations={automations} />
      {orgAdmin && (
        <Card title={t("admin.toolOffers.title")}>
          <ToolOffersAdmin org={org} />
        </Card>
      )}
    </div>
  );
}
