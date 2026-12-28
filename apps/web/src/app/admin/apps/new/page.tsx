// SPDX-License-Identifier: Apache-2.0
"use client";

import dynamic from "next/dynamic";

const AddCustomer = dynamic(() => import("@/components/admin/apps/add").then((m) => m.AddCustomer));

/** Administration › Apps › Add a customer (S112-34). */
export default function AddCustomerPage() {
  return <AddCustomer />;
}
