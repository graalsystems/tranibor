// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import { AdminOnly } from "@/components/admin/apps/common";
import { Customer } from "@/components/admin/apps/customer";

/** Administration › Apps › one customer (S112-34). Under `customers/`, so that no short name hides another page. */
export default function AdminCustomerPage() {
  const slug = decodeURIComponent(String(useParams().app));
  return <AdminOnly>{(org) => <Customer key={slug} org={org} slug={slug} />}</AdminOnly>;
}
