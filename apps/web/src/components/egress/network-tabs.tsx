// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Tabs, tabClasses } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type NetworkTab = "hosts" | "activity" | "settings";

const TABS: { id: NetworkTab; href: string; label: MessageKey }[] = [
  { id: "hosts", href: "/admin/egress", label: "admin.egress.tabHosts" },
  {
    id: "activity",
    href: "/admin/egress/activity",
    label: "admin.egress.tabActivity",
  },
  {
    id: "settings",
    href: "/admin/egress/settings",
    label: "admin.egress.tabSettings",
  },
];

/** Whether the person administers the organisation: what the API asks for the activity, the proxy and the gateway. */
export function useOrgAdmin(): boolean {
  const { org, me } = useSession();
  return (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
}

/**
 * The three pages of the organisation's network: the hosts Tranibor calls, what was reached or
 * refused, and the settings. On one page they were four screens, half of them empty forms. The API
 * reads the activity to administrators only, so the others have no tab for it.
 */
export function NetworkTabs({ active }: { active: NetworkTab }) {
  const { t } = useMessages();
  const admin = useOrgAdmin();
  return (
    <Tabs aria-label={t("admin.egress.tabs")} data-testid="network-tabs">
      {TABS.filter((tab) => admin || tab.id !== "activity").map((tab) => (
        <Link
          key={tab.id}
          href={tab.href}
          className={tabClasses(active === tab.id)}
          aria-current={active === tab.id ? "page" : undefined}
        >
          {t(tab.label)}
        </Link>
      ))}
    </Tabs>
  );
}
