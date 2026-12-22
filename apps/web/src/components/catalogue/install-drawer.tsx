// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { SidePanel } from "@/components/side-panel";
import { useMessages } from "@/lib/i18n";

/**
 * The side panel an install happens in (ADR 0065): the same shell for an MCP server (a name and a
 * secret reference) and for a skill (what it contains, and who must approve it). It is the console's
 * one side panel in its modal form (`SidePanel`, S91-36): it takes the focus, the page behind is inert,
 * and Escape, its Close button or a press on the backdrop closes it (the backdrop only while nothing typed in it
 * would be lost). Mounted means open.
 */
export function InstallDrawer({
  title,
  onClose,
  children,
  verb,
  wide = false,
  dirty,
}: {
  /** Names what is being installed; data keeps its case. */
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** What the panel does to `title`: install by default, "Projects for" when it enables per project. */
  verb?: string;
  /** A panel that holds a table of tools: wider than the form's. */
  wide?: boolean;
  /** Whether its form holds unsaved input; left out, any edit inside counts (`SidePanel`). */
  dirty?: boolean;
}) {
  const { t } = useMessages();
  return (
    <SidePanel
      modal
      open
      onClose={onClose}
      testId="install-drawer"
      dirty={dirty}
      defaultWidth={wide ? 672 : 448}
      title={
        <>
          {verb ?? t("assistants.catalogue.install")} <span data-verbatim>{title}</span>
        </>
      }
    >
      <div className="flex flex-col gap-4 p-6">{children}</div>
    </SidePanel>
  );
}
