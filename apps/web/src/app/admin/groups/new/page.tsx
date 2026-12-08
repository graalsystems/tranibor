// SPDX-License-Identifier: Apache-2.0
"use client";

import { NewGroup } from "@/components/groups/groups-list";
import { Empty, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { canManageGroups } from "@/lib/memberships";
import { useSession } from "@/lib/session";

/** Create a group: the creation page of the groups' list (ADR 0265 §4), the administrator's. */
export default function NewGroupPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  if (!canManageGroups(me?.memberships ?? [], org))
    return <ErrorNote>{t("admin.groups.forbidden", { org })}</ErrorNote>;
  return <NewGroup org={org} />;
}
