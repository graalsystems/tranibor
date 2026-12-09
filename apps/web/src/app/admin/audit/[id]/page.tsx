// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { AuditEntryView } from "@/components/admin/audit/audit-entry-view";
import { useSession } from "@/lib/session";

/** One audit entry (ADR 0276): reached from the audit log's Trace column. */
export default function AuditEntryPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { org } = useSession();
  return <AuditEntryView id={decodeURIComponent(id)} org={org ?? null} />;
}
