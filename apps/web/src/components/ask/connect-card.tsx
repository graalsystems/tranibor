// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Alert, buttonClasses } from "@/components/ui";
import { useSourceTitle } from "@/components/source-name";
import type { ConnectLink } from "@/lib/assistants";
import { connectHref } from "@/lib/connect-return";
import { useMessages } from "@/lib/i18n";

/**
 * "Connect your <service> account": shown when a source could not be read because the person has not
 * connected her own account there (S63-67). It says plainly that the source was not read, and the button opens
 * the existing connection flow, which brings her back to this discussion when she is done.
 */
export function ConnectCards({ links }: { links: readonly ConnectLink[] }) {
  const { t } = useMessages();
  const pathname = usePathname();
  const titleOf = useSourceTitle();
  if (links.length === 0) return null;
  const here = pathname ? `${pathname}${typeof window === "undefined" ? "" : window.location.search}` : null;
  return (
    <div className="space-y-2" data-testid="connect-cards">
      {links.map((link) => {
        const name = titleOf(link.connector);
        return (
          <Alert key={link.href} tone="warn" title={t("ask.connectTitle", { name })}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm">{t("ask.connectBody", { name })}</p>
              <Link href={connectHref(link.href, here)} className={buttonClasses("secondary", "sm")}>
                {t("ask.connectAction", { name })}
              </Link>
            </div>
          </Alert>
        );
      })}
    </div>
  );
}

/** Links that are not already shown by `shown` (one card per source, wherever it is first told). */
export function withoutLinks(links: readonly ConnectLink[], shown: readonly ConnectLink[]): ConnectLink[] {
  const known = new Set(shown.map((l) => l.href));
  return links.filter((l) => !known.has(l.href));
}
