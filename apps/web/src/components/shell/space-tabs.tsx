// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useMessages, type MessageKey } from "@/lib/i18n";

export interface SpaceTab {
  href: string;
  key: MessageKey;
}

/**
 * The tabs of a space that gathers several pages under one entry of the sidebar: Connectors (and its plugins),
 * Knowledge (and the memories). A tab is current on its page and every page below it.
 */
export function SpaceTabs({ tabs, label, testId }: { tabs: SpaceTab[]; label: MessageKey; testId?: string }) {
  const pathname = usePathname() ?? "";
  const { t } = useMessages();
  return (
    <nav aria-label={t(label)} className="border-b border-line" data-testid={testId}>
      <ul className="-mb-px flex flex-wrap gap-4 text-sm">
        {tabs.map((tab) => {
          const current = pathname === tab.href || pathname.startsWith(`${tab.href}/`);
          return (
            <li key={tab.href}>
              <Link
                href={tab.href}
                aria-current={current ? "page" : undefined}
                className={`inline-block border-b-2 px-1 pb-2 no-underline ${
                  current ? "border-primary font-medium text-ink" : "border-transparent text-ink-muted hover:text-ink"
                }`}
              >
                {t(tab.key)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** The faces of what agents reach (2026-12-02), and the plugins that bring them (S91-33: one entry in the sidebar). */
export const CONNECTOR_TABS: SpaceTab[] = [
  { href: "/connectors/installed", key: "shell.connectors.installed" },
  { href: "/connectors/mcp-servers", key: "shell.nav.mcpServers" },
  { href: "/connectors/types", key: "shell.nav.connectorTypes" },
  { href: "/library/plugins", key: "shell.nav.plugins" },
];

/** What agents know: the knowledge bases and the memories (S91-33: one entry in the sidebar). */
export const KNOWLEDGE_TABS: SpaceTab[] = [
  { href: "/knowledge", key: "shell.nav.knowledgeBases" },
  { href: "/memories", key: "shell.nav.memories" },
];
