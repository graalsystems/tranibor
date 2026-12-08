// SPDX-License-Identifier: Apache-2.0
"use client";

import { AuditLog } from "@/components/admin/audit-log";

/** The audit log: filtered by actor and by kind of target on the server, searched, paged, exportable. */
export default function AuditPage() {
  return <AuditLog />;
}
