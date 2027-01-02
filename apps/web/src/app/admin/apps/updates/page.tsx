// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AdminOnly } from "@/components/admin/apps/common";
import { Updates } from "@/components/admin/apps/rollouts/updates";

/** Administration › Apps › Updates (S112-44, ADR 0393): the customers moved from one version to the next. */
export default function AdminAppUpdatesPage() {
  return (
    <Suspense>
      <Page />
    </Suspense>
  );
}

function Page() {
  const app = useSearchParams().get("app") ?? "";
  return <AdminOnly>{(org) => <Updates key={app} org={org} asked={app} />}</AdminOnly>;
}
