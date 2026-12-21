// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgSpacesCard } from "@/components/admin/org-spaces";
import { SpacePolicyCard } from "@/components/admin/space-policy";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * Administration › Spaces (ADR 0348 §6 and §7): the organisation's policy of its members' spaces, then each member's
 * space as amounts and counts — never what is in it. The organisation's administrator's; the API refuses anyone else.
 */
export default function AdminSpacesPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  return (
    <div className="space-y-6">
      <SpacePolicyCard org={org} canEdit={orgAdmin} />
      <OrgSpacesCard org={org} canEdit={orgAdmin} />
    </div>
  );
}
