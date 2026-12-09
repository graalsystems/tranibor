// SPDX-License-Identifier: Apache-2.0
"use client";

import { AuditLog } from "@/components/admin/audit-log";

/** The audit log: filtered on the server, searched, paged, exportable; each row opens its entry (`/admin/audit/[id]`). */
export default function AuditPage() {
  return <AuditLog />;
}
