// SPDX-License-Identifier: Apache-2.0
"use client";

import { Suspense, use } from "react";
import { PluginView } from "@/components/plugins/plugin-view";

/**
 * Library → Plugins → one plugin (rule A, ADR 0265, OR-1209-plugins), installed or not: what waits for a
 * second administrator, what is installed, and what each source offers. A plugin called like a static
 * segment of the library (`installed`, `profile`) opens `/library/plugins/installed?name=` instead.
 */
export default function PluginPage({
  params,
}: {
  params: Promise<{ name: string }>;
}) {
  const { name } = use(params);
  return (
    <Suspense>
      <PluginView name={decodeURIComponent(name)} />
    </Suspense>
  );
}
