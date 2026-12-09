// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PluginView } from "@/components/plugins/plugin-view";

/**
 * `/library/plugins/installed?name=<plugin>`: the address a plugin's page had before it opened at
 * `/library/plugins/<plugin>` (bookmarks, documentation), and the one a plugin named like a static segment
 * of the library (`installed`, `profile`) still opens (`pluginHref`). It shows the plugin's page itself.
 */
export default function InstalledPluginAlias() {
  return (
    <Suspense>
      <Alias />
    </Suspense>
  );
}

function Alias() {
  return <PluginView name={useSearchParams().get("name") ?? ""} />;
}
