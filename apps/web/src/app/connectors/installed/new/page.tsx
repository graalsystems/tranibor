// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Suspense } from "react";
import { DeclareInstance } from "@/components/connectors/declare-connector";
import { OrgPageHeader } from "@/components/org-page-header";
import { Breadcrumbs, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * Adding a connector, on a page of its own (ADR 0265, OR-1204-22): from the libraries (a well-known MCP
 * server, a connector type), or declared by hand with its type, settings and secrets. `?type=` preselects
 * the type (the knowledge and model forms link here).
 */
export default function NewConnectorPage() {
  const { org } = useSession();
  const { t } = useMessages();
  return (
    <div className="space-y-5">
      <Breadcrumbs
        steps={[
          { label: t("admin.connectors.title"), href: "/connectors/installed" },
          { label: t("admin.connectors.table.create") },
        ]}
      />
      <OrgPageHeader title={t("admin.connectors.table.create")} />
      <aside
        className="max-w-3xl rounded border border-line bg-surface px-3 py-2 text-sm"
        aria-label={t("admin.connectors.addFromLibrary")}
        data-testid="add-from-catalogues"
      >
        <strong>{t("admin.connectors.addFromLibrary")}</strong>
        <span className="text-ink-muted"> — </span>
        <Link href="/connectors/mcp-servers" className="underline">
          {t("admin.connectors.browseMcp")}
        </Link>
        <span className="text-ink-muted"> · </span>
        <Link href="/connectors/types" className="underline">
          {t("admin.connectors.browseTypes")}
        </Link>
      </aside>
      {org ? (
        <Suspense>
          <DeclareInstance org={org} />
        </Suspense>
      ) : (
        <Empty>{t("admin.common.readingSession")}</Empty>
      )}
    </div>
  );
}
