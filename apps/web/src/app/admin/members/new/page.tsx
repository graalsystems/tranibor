// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { InviteMemberForm } from "@/components/invite-member-form";
import { AdditiveRolesNote } from "@/components/members";
import { memberHref } from "@/components/org-members-list";
import { Card, Empty, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { canManageGroups } from "@/lib/memberships";
import { useSession } from "@/lib/session";

/**
 * Invite a member (OR-1204-14, ADR 0265 §4): the creation page of the members' list. The person is
 * invited to the organisation or to one of its projects; once written, the page opens their member page.
 */
export default function InviteMemberPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const [refusal, setRefusal] = useState<string | null>(null);
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  if (!canManageGroups(me?.memberships ?? [], org))
    return <ErrorNote>{t("partsB.memberInvite.forbidden", { org })}</ErrorNote>;
  return (
    <Card title={t("partsB.memberInvite.title")}>
      <div className="space-y-4">
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("partsB.memberInvite.intro")}
        </p>
        <AdditiveRolesNote />
        <InviteMemberForm
          org={org}
          onInvited={async (written) => {
            setRefusal(null);
            await client.invalidateQueries({ queryKey: ["members", org] });
            router.push(
              written.user_id ? memberHref(written.user_id) : "/admin/members",
            );
          }}
          onRefused={setRefusal}
        />
        {refusal && <ErrorNote>{refusal}</ErrorNote>}
        <p className="text-sm">
          <Link href="/admin/members">{t("partsB.memberInvite.back")}</Link>
        </p>
      </div>
    </Card>
  );
}
