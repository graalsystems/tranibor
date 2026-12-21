// SPDX-License-Identifier: Apache-2.0
"use client";

import { Suspense } from "react";
import { DataClassesPanel } from "@/components/admin/data-classes";

/**
 * Which models may see which class of data (ADR 0351, S106-19): the mode, the default class, the rules said in
 * words and edited through a form, and the report of what the policy does. The title comes from the layout.
 */
export default function DataClassesPage() {
  // The report keeps its filters in the address: reading them needs a boundary.
  return (
    <Suspense fallback={null}>
      <DataClassesPanel />
    </Suspense>
  );
}
