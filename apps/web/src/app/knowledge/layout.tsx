// SPDX-License-Identifier: Apache-2.0
"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { KNOWLEDGE_TABS, SpaceTabs } from "@/components/shell/space-tabs";

/**
 * The Knowledge space (S91-33): the knowledge bases and the memories, one entry of the sidebar. The tabs head the two
 * lists only: a base's or a memory's own page has its own header and sections.
 */
export default function Layout({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  if (!KNOWLEDGE_TABS.some((tab) => tab.href === pathname)) return <>{children}</>;
  return (
    <div className="space-y-4">
      <SpaceTabs tabs={KNOWLEDGE_TABS} label="shell.knowledge.tabs" testId="knowledge-tabs" />
      {children}
    </div>
  );
}
