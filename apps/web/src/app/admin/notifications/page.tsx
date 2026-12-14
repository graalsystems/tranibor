// SPDX-License-Identifier: Apache-2.0
"use client";

import { NoticeConnectorsAdmin } from "@/components/admin/notice-connectors";
import { OrgNoticeRulesAdmin } from "@/components/admin/org-notice-rules";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** The channels the organisation offers its members (ADR 0246 §4), then where its own events go (ADR 0294 §4). */
export default function NotificationsPage() {
  const { org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return (
    <div className="space-y-8">
      <NoticeConnectorsAdmin org={org} />
      <OrgNoticeRulesAdmin org={org} />
    </div>
  );
}
