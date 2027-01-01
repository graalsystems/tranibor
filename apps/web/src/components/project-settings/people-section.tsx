// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ConfidentialCard } from "@/components/project-settings/confidential-card";
import { MachineAccounts } from "@/components/project-settings/machine-accounts";
import { ResponsibleRuleCard } from "@/components/project-settings/responsible-rule-card";
import { SettingsSection } from "@/components/project-settings/section";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMemberPages } from "@/lib/member-pages";
import { useSession } from "@/lib/session";
import type { Membership } from "@/lib/types";
import { rich } from "@/components/project/rich";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/** The roles' names, one and many (ADR 0241). */
const ROLE_NAMES: Record<string, [MessageKey, MessageKey]> = {
  viewer: ["project.people.role.viewerOne", "project.people.role.viewerMany"],
  contributor: [
    "project.people.role.contributorOne",
    "project.people.role.contributorMany",
  ],
  approver: [
    "project.people.role.approverOne",
    "project.people.role.approverMany",
  ],
  project_owner: [
    "project.people.role.project_ownerOne",
    "project.people.role.project_ownerMany",
  ],
  org_admin: [
    "project.people.role.org_adminOne",
    "project.people.role.org_adminMany",
  ],
};

/** `2 project owners, 1 developer`: the members of the project, counted by role. */
export function countByRole(
  members: Membership[],
  t: Translate = english,
): string {
  const counts = new Map<string, number>();
  for (const m of members) counts.set(m.role, (counts.get(m.role) ?? 0) + 1);
  return [...counts.entries()]
    .map(([role, n]) => {
      const names = ROLE_NAMES[role];
      return names
        ? `${n} ${t(names[n > 1 ? 1 : 0])}`
        : `${n} ${role.replaceAll("_", " ")}${n > 1 ? "s" : ""}`;
    })
    .join(", ");
}

/** Who works on the project. The members and the groups have their own pages: this section counts and points. */
export function PeopleSection({ slug }: { slug: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const members = useMemberPages(org, { project: slug });
  const readiness = useQuery({
    queryKey: ["readiness", slug],
    queryFn: () => api.projectReadiness(slug),
  });
  const gaps = (readiness.data?.items ?? []).filter(
    (i) =>
      i.section === "people" && i.state !== "done" && i.state !== "not_needed",
  );
  const projectMembers = members.rows.filter((m) => m.project_slug === slug);
  return (
    <SettingsSection
      id="people"
      title={t("project.people.title")}
      lead={t("project.people.lead")}
    >
      <ConfidentialCard slug={slug} />
      <Card title={t("project.people.members")}>
        <p className="text-sm" data-testid="people-count">
          {projectMembers.length === 0
            ? t("project.people.none")
            : t(
                members.hasMore
                  ? "project.people.countAtLeast"
                  : "project.people.count",
                {
                  count: projectMembers.length,
                  roles: countByRole(projectMembers, t),
                },
              )}
        </p>
        {gaps.length > 0 && (
          <ul
            className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-warn"
            data-testid="people-gaps"
          >
            {gaps.map((gap) => (
              <li key={gap.id}>
                {rich(t("project.people.gap"), {
                  title: gap.title,
                  detail: <span className="text-ink-muted">{gap.detail}</span>,
                })}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-xs">
          <Link href={`/p/${slug}/members`}>
            {t("project.people.openMembers")}
          </Link>
        </p>
      </Card>
      <ResponsibleRuleCard slug={slug} members={members.rows} />
      <MachineAccounts slug={slug} />
    </SettingsSection>
  );
}
