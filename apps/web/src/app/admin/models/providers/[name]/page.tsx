// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { ProviderPanel } from "@/components/model-provider";

/** One model provider (ADR 0258; OR-1204A, ADR 0265): its key, its test, its removal, opened from the list. */
export default function ModelProviderPage({
  params,
}: {
  params: Promise<{ name: string }>;
}) {
  const { name } = use(params);
  return <ProviderPanel name={decodeURIComponent(name)} />;
}
