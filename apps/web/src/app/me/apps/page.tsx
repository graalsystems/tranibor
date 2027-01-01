// SPDX-License-Identifier: Apache-2.0
"use client";

import { PersonalApps } from "@/components/me/personal-apps";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** The apps a member installs for themselves, with their own accounts (ADR 0401). */
export default function MyAppsPage() {
  const { t } = useMessages();
  const { org } = useSession();
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("myApps.title")} eyebrow={t("shell.accountPage.title")} />
      {org && <PersonalApps org={org} />}
    </div>
  );
}
