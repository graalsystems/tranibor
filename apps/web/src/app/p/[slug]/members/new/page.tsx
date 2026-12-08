// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { InviteMemberForm } from "@/components/invite-member-form";
import { AdditiveRolesNote } from "@/components/members";
import { managesProject } from "@/components/members-table";
import { Card, Empty, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * Invite someone to a project (rule A, ADR 0265 §4): the creation page of the project's members list,
 * for an organisation administrator or an owner of the project. Once written, the list opens again.
 */
export default function InviteProjectMemberPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { me, org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const [refusal, setRefusal] = useState<string | null>(null);
  const back = `/p/${encodeURIComponent(slug)}/members`;
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  if (!managesProject(me?.memberships ?? [], org, slug))
    return (
      <ErrorNote>
        {t("partsB.memberInvite.forbiddenProject", { project: slug })}
      </ErrorNote>
    );
  return (
    <Card title={t("partsB.memberInvite.titleProject")}>
      <div className="space-y-4">
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("partsB.memberInvite.introProject", { project: slug })}
        </p>
        <AdditiveRolesNote />
        <InviteMemberForm
          org={org}
          project={slug}
          onInvited={async () => {
            setRefusal(null);
            await client.invalidateQueries({ queryKey: ["members", org] });
            router.push(back);
          }}
          onRefused={setRefusal}
        />
        {refusal && <ErrorNote>{refusal}</ErrorNote>}
        <p className="text-sm">
          <Link href={back}>{t("partsB.memberInvite.back")}</Link>
        </p>
      </div>
    </Card>
  );
}
