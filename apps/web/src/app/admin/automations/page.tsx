// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgAutomationsCard, useAutomations } from "@/components/admin/automations";
import { ToolOffersAdmin } from "@/components/admin/tool-offers";
import { AutomationGrantsAdmin } from "@/components/automation-grants-admin";
import { Card, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The organisation's automations (ADR 0334): whether members' recipes may call their connectors (`automations`,
 * S102-10), above the reads of service connectors granted to their automations (S102-09), which take effect only
 * while it is on. Their own page and their own entry in the administration, apart from what Ask can read. Below
 * them, the tools members offer to groups, which an organisation administrator approves (S102-11, ADR 0338 §1).
 */
export default function AdminAutomationsPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const automations = useAutomations(org);
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  return (
    <div className="space-y-6">
      <OrgAutomationsCard org={org} canEdit={orgAdmin} />
      <Card title={t("admin.automationGrants.title")}>
        <AutomationGrantsAdmin org={org} automations={automations} />
      </Card>
      {orgAdmin && (
        <Card title={t("admin.toolOffers.title")}>
          <ToolOffersAdmin org={org} />
        </Card>
      )}
    </div>
  );
}
