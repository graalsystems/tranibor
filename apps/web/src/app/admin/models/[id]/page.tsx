// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { ModelEntryPanel } from "@/components/model-entry";

/** One model of the organisation's catalogue (OR-1204A, ADR 0265): its settings, opened from the list. */
export default function ModelEntryPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return <ModelEntryPanel id={decodeURIComponent(id)} />;
}
