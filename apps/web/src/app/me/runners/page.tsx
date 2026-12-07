// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgPageHeader } from "@/components/org-page-header";
import { MyRunners } from "@/components/runners/my-runners";
import { useMessages } from "@/lib/i18n";

/** My runner (S89-54): the person's own machines, and where Claude is connected on each. */
export default function MyRunnersPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("shell.myRunners.title")} eyebrow={t("shell.nav.assistants")} />
      <MyRunners />
    </div>
  );
}
