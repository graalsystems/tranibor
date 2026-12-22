// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSession } from "@/lib/session";

/** Whether the signed-in person administers `org` as a whole, not one of its projects. */
export function useOrgAdmin(): boolean {
  const { me, org } = useSession();
  return (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
}
