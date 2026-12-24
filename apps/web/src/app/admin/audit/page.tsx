// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AuditLog } from "@/components/admin/audit-log";

function Log() {
  return <AuditLog person={useSearchParams().get("person") ?? ""} />;
}

/**
 * The audit log: filtered on the server, searched, paged, exportable; each row opens its entry
 * (`/admin/audit/[id]`). `?person=<id>` keeps what names one person, as a member's page links it.
 */
export default function AuditPage() {
  return (
    <Suspense>
      <Log />
    </Suspense>
  );
}
