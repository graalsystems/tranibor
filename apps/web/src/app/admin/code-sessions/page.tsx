// SPDX-License-Identifier: Apache-2.0
"use client";

import { CodeSessionsSettingCard, OpenCodeSessionsCard } from "@/components/admin/code-sessions";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The organisation's code sessions (ADR 0344): whether people may open one, its budget and its longest duration, a
 * sentence of what a local session guarantees and does not, and the open sessions, which the people who govern
 * their project can revoke.
 */
export default function AdminCodeSessionsPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  return (
    <div className="space-y-6">
      <CodeSessionsSettingCard org={org} canEdit={orgAdmin} />
      <OpenCodeSessionsCard org={org} />
    </div>
  );
}
