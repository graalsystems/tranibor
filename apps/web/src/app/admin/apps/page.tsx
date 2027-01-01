// SPDX-License-Identifier: Apache-2.0
"use client";

import { AdminOnly } from "@/components/admin/apps/common";
import { CustomersList } from "@/components/admin/apps/list";
import { AppSettings } from "@/components/admin/apps/section-settings";

/** Administration › Apps (S112-34, ADR 0393): what a partner opens every morning. */
export default function AdminAppsPage() {
  return (
    <AdminOnly>
      {(org) => (
        <div className="space-y-6">
          <CustomersList org={org} />
          <AppSettings org={org} />
        </div>
      )}
    </AdminOnly>
  );
}
