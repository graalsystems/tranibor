// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgArtifactsPagesCard } from "@/components/admin/artifacts-pages";
import { OrgArtifactsSharingCard } from "@/components/admin/artifacts-sharing";
import { SectionBlocks } from "@/components/admin/section";
import { ErrorNote, Lead } from "@/components/ui";
import { useAdminSections } from "@/lib/admin-sections";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * Everything an organisation decides about artifacts, on one page (S95-18): the core's two settings, which sat in
 * the overview, then what an extension adds for them (a section whose `page` is `artifacts`, ADR 0032), which used
 * to be an entry of its own with the same name.
 */
export default function ArtifactsSettingsPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const sections = useAdminSections(org);
  const orgAdmin = (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  return (
    <div className="max-w-4xl space-y-4">
      <Lead>{t("admin.artifacts.lead")}</Lead>
      <OrgArtifactsPagesCard org={org} canEdit={orgAdmin} />
      <OrgArtifactsSharingCard org={org} canEdit={orgAdmin} />
      {sections.error && <ErrorNote>{String(sections.error)}</ErrorNote>}
      {(sections.data ?? [])
        .filter((section) => section.page === "artifacts")
        .map((section) => (
          <SectionBlocks key={section.id} section={section} org={org} />
        ))}
    </div>
  );
}
