// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AdminHome } from "@/components/admin/admin-home";

/**
 * The administration's overview (owner review of 2026-12-22): what waits for a decision, what is spent, what
 * runs, then every section as a link. It holds no form: each setting is on its section's page (ADR 0032).
 */
export default function AdminPage() {
  const router = useRouter();
  // The policy ceiling was a card of this page: a link kept to its anchor leads to its own page.
  useEffect(() => {
    if (window.location.hash === "#policy-ceiling")
      router.replace("/admin/policy-ceiling");
  }, [router]);
  return <AdminHome />;
}
