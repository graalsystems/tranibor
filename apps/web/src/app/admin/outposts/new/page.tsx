// SPDX-License-Identifier: Apache-2.0
"use client";

import { NewOutpostPage } from "@/components/outposts/outposts-list";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** Create an outpost: the creation page of the outposts' list (ADR 0265 §4). The API judges who may. */
export default function NewOutpostRoute() {
  const { org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return <NewOutpostPage org={org} />;
}
