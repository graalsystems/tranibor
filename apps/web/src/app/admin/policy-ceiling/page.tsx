// SPDX-License-Identifier: Apache-2.0
"use client";

import { PolicyCeilingCard } from "@/components/admin/policy-ceiling";
import { useOrgAdmin } from "@/lib/org-admin";
import { useSession } from "@/lib/session";

/** The caps every project policy of the organisation stays under (S27-05), on a page of their own. */
export default function PolicyCeilingPage() {
  const { org } = useSession();
  const canEdit = useOrgAdmin();
  return <PolicyCeilingCard org={org} canEdit={canEdit} />;
}
