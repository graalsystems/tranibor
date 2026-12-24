// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { UsagePage } from "@/components/admin/usage";

function Usage() {
  const params = useSearchParams();
  return <UsagePage platform={params.get("scope") === "platform"} organisation={params.get("org")} />;
}

/**
 * The organisation's usage, month by month (ADR 0383). `?scope=platform` is every organisation, for a platform
 * administrator, and `&org=<slug>` one of them.
 */
export default function AdminUsagePage() {
  return (
    <Suspense>
      <Usage />
    </Suspense>
  );
}
