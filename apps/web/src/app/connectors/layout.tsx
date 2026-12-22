// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { CONNECTOR_TABS, SpaceTabs } from "@/components/shell/space-tabs";

export { CONNECTOR_TABS };

/**
 * One Connectors space, where the administration's "Installed connectors" and the library's two
 * catalogues used to be three pages in two places; the plugins are its last tab (S91-33). Members read every
 * tab; what only an administrator may do is refused by the API with its reason, as before.
 */
export default function ConnectorsLayout({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-4">
      <SpaceTabs tabs={CONNECTOR_TABS} label="shell.connectors.tabs" testId="connector-tabs" />
      {children}
    </div>
  );
}
