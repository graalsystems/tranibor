// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { InstanceIdentityCard } from "@/components/admin/instance-identity";
import { PeopleAccountsCard } from "@/components/admin/people-accounts";
import { IdentityOverview } from "@/components/admin/identity-overview";
import { IdentitySection } from "@/components/admin/identity-section";
import { isIdentitySection } from "@/components/shell/navigation";
import { useAdminSections } from "@/lib/admin-sections";
import { ApiError, api } from "@/lib/api";
import { Empty, ReadState, Heading, Lead } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { keptBlocks } from "@/lib/identity";

/**
 * Identity, in one place (S44-04; presentation cleanup OR-1209-identity): at a glance, how people sign in to the instance (the core's read-only card,
 * platform administrators only) and the identity sections a plugin declares (an icon of
 * `IDENTITY_ICONS`) — single sign-on, directory provisioning. They were three entries: this card on
 * the Platform page, and two plugin sections, one of them showing the same rows as the card.
 */
export default function IdentityPage() {
  const { org } = useSession();
  const { t } = useMessages();
  const sections = useAdminSections(org);
  const instance = useQuery({
    queryKey: ["platform-identity"],
    queryFn: () => api.platformIdentity(),
    retry: false,
  });
  const identity = (sections.data ?? [])
    .filter(isIdentitySection)
    .filter((section) => keptBlocks(section).length > 0);
  const nothing =
    sections.data !== undefined &&
    identity.length === 0 &&
    instance.error instanceof ApiError &&
    instance.error.status === 403;
  return (
    <div className="space-y-6">
      <Lead>{t("admin.identity.lead", { org })}</Lead>
      <IdentityOverview sections={identity} org={org} />
      <InstanceIdentityCard />
      <PeopleAccountsCard />
      <ReadState lecture={sections} quoi={t("admin.identity.reading")} />
      {nothing && (
        <Empty title={t("admin.identity.empty.title")}>
          {t("admin.identity.empty.body", { org })}
        </Empty>
      )}
      {identity.map((section) => (
        <section
          key={section.id}
          id={section.id}
          className="space-y-3"
          aria-labelledby={`${section.id}-title`}
        >
          <Heading as="h2" size="lg" id={`${section.id}-title`}>
            {section.title}
          </Heading>
          <IdentitySection section={section} org={org} />
        </section>
      ))}
    </div>
  );
}
