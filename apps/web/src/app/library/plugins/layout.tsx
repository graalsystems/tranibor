// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { CONNECTOR_TABS, SpaceTabs } from "@/components/shell/space-tabs";

/** The plugins are a tab of the Connectors space (S91-33): the sidebar's Connectors entry leads here too. */
export default function PluginsLayout({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-4">
      <SpaceTabs tabs={CONNECTOR_TABS} label="shell.connectors.tabs" testId="connector-tabs" />
      {children}
    </div>
  );
}
