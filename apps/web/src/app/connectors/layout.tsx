// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** The three faces of what agents reach (2026-12-02): installed here, offered as MCP servers, offered as types. */
export const CONNECTOR_TABS: { href: string; key: MessageKey }[] = [
  { href: "/connectors/installed", key: "shell.connectors.installed" },
  { href: "/connectors/mcp-servers", key: "shell.nav.mcpServers" },
  { href: "/connectors/types", key: "shell.nav.connectorTypes" },
];

/**
 * One Connectors space, where the administration's "Installed connectors" and the library's two
 * catalogues used to be three pages in two places. Members read every tab; what only an
 * administrator may do is refused by the API with its reason, as before.
 */
export default function ConnectorsLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  const { t } = useMessages();
  return (
    <div className="space-y-4">
      <nav aria-label={t("shell.connectors.tabs")} className="border-b border-line" data-testid="connector-tabs">
        <ul className="-mb-px flex flex-wrap gap-4 text-sm">
          {CONNECTOR_TABS.map((tab) => {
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
      {children}
    </div>
  );
}
