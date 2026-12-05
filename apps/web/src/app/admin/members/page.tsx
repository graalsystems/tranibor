// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgMembersList } from "@/components/org-members-list";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { canManageGroups } from "@/lib/memberships";
import { useSession } from "@/lib/session";

/**
 * The organisation's members (S30-06, OR-1204-14): a read-only table, one row per person, each opening the
 * member's page — their role, their projects and groups, their linked forge accounts, their removal. An
 * administrator invites from a page of its own (`/admin/members/new`). The last administrator cannot
 * leave: the API refuses it (409), and the member's page says so.
 */
export default function MembersPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return (
    <OrgMembersList
      org={org}
      canInvite={canManageGroups(me?.memberships ?? [], org)}
    />
  );
}
