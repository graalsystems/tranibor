// SPDX-License-Identifier: Apache-2.0
"use client";

/** What the pages of Administration › Apps (S112-34) share: who may read them, a status, the way into a project. */
import Link from "next/link";
import { useState, type ReactNode } from "react";
import type { AppInstallation } from "@tranibor/contracts/api";
import { Badge, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useOrgAdmin } from "@/lib/org-admin";
import { useSession } from "@/lib/session";

/** `app:manage` is the organisation's administrator's: anyone else is told so, and nothing is read. */
export function AdminOnly({ children }: { children: (org: string) => ReactNode }) {
  const { org, me } = useSession();
  const admin = useOrgAdmin();
  const { t } = useMessages();
  // Until the memberships are read, nobody is told they may not.
  if (!org || !me) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return admin ? <>{children(org)}</> : <Empty>{t("appsAdmin.adminOnly")}</Empty>;
}

export const customerHref = (slug: string) => `/admin/apps/customers/${encodeURIComponent(slug)}`;
export const projectHref = (slug: string) => `/p/${encodeURIComponent(slug)}`;

export function StatusBadge({ status }: { status: AppInstallation["status"] }) {
  const { t } = useMessages();
  return (
    <Badge tone={status === "ready" ? "ok" : status === "suspended" ? "neutral" : "warn"}>
      {t(`appsAdmin.status.${status}`)}
    </Badge>
  );
}

/** "Open the project", or, without a role on it, who can give one: the list shows the customer either way. */
export function ProjectAccess({ installation }: { installation: AppInstallation }) {
  const { t } = useMessages();
  if (installation.may_open)
    return (
      <Link href={projectHref(installation.project.slug)} className="underline">
        {t("appsAdmin.openProject")}
      </Link>
    );
  return <AskAccess names={installation.owners ?? []} />;
}

/** A button and not `<details>`: a table's row opens on a click anywhere but on a control. */
function AskAccess({ names }: { names: string[] }) {
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" className="cursor-pointer underline" aria-expanded={open} onClick={() => setOpen(!open)}>
        {t("appsAdmin.askAccess")}
      </button>
      {open && (
        <p className="max-w-xs text-xs text-ink-muted">
          {names.length > 0
            ? t("appsAdmin.askAccessFrom", { names: names.join(", ") })
            : t("appsAdmin.askAccessNobody")}
        </p>
      )}
    </div>
  );
}

export const said = (cause: unknown, fallback: string): string =>
  cause instanceof Error ? cause.message : fallback;
