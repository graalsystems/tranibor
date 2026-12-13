// SPDX-License-Identifier: Apache-2.0
"use client";

import { NoticeConnectorsAdmin } from "@/components/admin/notice-connectors";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** The notice channels the organisation offers its members, and what carries each one (ADR 0246 §4). */
export default function NotificationsPage() {
  const { org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return <NoticeConnectorsAdmin org={org} />;
}
