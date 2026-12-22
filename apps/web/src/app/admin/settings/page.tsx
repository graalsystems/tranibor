// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgSettings } from "@/components/admin/org-settings";
import { OrgSlugCard } from "@/components/admin/org-slug";
import { useOrgAdmin } from "@/lib/org-admin";
import { useSession } from "@/lib/session";

/** The organisation's own settings: what it is called and how it reads, the rules of its runs, its slug. */
export default function OrgSettingsPage() {
  const { org } = useSession();
  const canEdit = useOrgAdmin();
  return (
    <div className="space-y-4">
      {/* Keyed by the organisation: another one's unsaved choices are not this one's. */}
      <OrgSettings key={org} org={org} canEdit={canEdit} />
      <OrgSlugCard org={org} />
    </div>
  );
}
