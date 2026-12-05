// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AssistantDefaults } from "@/components/assistants/assistant-defaults";
import {
  InstallAssistant,
  audienceLabel,
} from "@/components/assistants/install-assistant";
import { DataTable, type DataColumn } from "@/components/data-table";
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, ErrorNote, ReadState, buttonClasses } from "@/components/ui";
import { assistantsApi, type Assistant } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const STATUS_TONE = {
  ready: "succeeded",
  incomplete: "waiting",
  suspended: "neutral",
} as const;

/** Where an installation is managed. */
export function installationHref(slug: string): string {
  return `/assistants/manage/${encodeURIComponent(slug)}`;
}

/** Where an administrator creates (installs) an assistant: a page of its own (rule A, ADR 0265). */
export const NEW_ASSISTANT_HREF = "/assistants/manage/new";

/** An organisation administrator of the session's organisation. */
function useOrgAdmin(): boolean {
  const { org, me } = useSession();
  return (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
}

/** The installations an owner manages, as a table (rule A, ADR 0265); an administrator creates another
 * on its own page, and chooses which assistant answers each kind of discussion. */
export function InstallationsList() {
  const { t } = useMessages();
  const { org } = useSession();
  const installations = useQuery({
    queryKey: ["installations", org],
    queryFn: () => assistantsApi.installations(org),
  });
  const admin = useOrgAdmin();
  const items = installations.data?.items ?? [];
  const columns: DataColumn<Assistant>[] = [
    {
      key: "name",
      header: t("assistants.install.assistant"),
      cell: (a) => <span data-verbatim>{a.display_name ?? a.assistant_name}</span>,
      sortValue: (a) => a.display_name ?? a.assistant_name,
    },
    {
      key: "plugin",
      header: t("assistants.install.plugin"),
      cell: (a) => (
        <span className="text-ink-muted" data-verbatim>
          {a.plugin} {a.plugin_version}
        </span>
      ),
      sortValue: (a) => a.plugin,
    },
    {
      key: "channel",
      header: t("assistants.install.channel"),
      cell: (a) => a.channel,
      sortValue: (a) => a.channel,
    },
    {
      key: "audience",
      header: t("assistants.installations.audienceHeader"),
      cell: (a) => audienceLabel(a.audience_groups, t),
    },
    {
      key: "status",
      header: t("assistants.installations.status"),
      cell: (a) => (
        <Badge tone={STATUS_TONE[a.status]}>
          {t(`assistants.status.${a.status}`)}
        </Badge>
      ),
      sortValue: (a) => a.status,
    },
  ];
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("assistants.installations.title")}
        eyebrow={t("assistants.installations.eyebrow")}
        description={t("assistants.installations.description")}
        actions={
          <Link href="/assistants" className={buttonClasses("secondary")}>
            {t("assistants.common.assistants")}
          </Link>
        }
      />
      <ReadState
        lecture={installations}
        quoi={t("assistants.installations.reading")}
      />
      {installations.data && (
        <DataTable
          rows={items}
          columns={columns}
          rowKey={(a) => a.slug}
          searchText={(a) =>
            [
              a.slug,
              a.display_name ?? "",
              a.assistant_name,
              a.plugin,
              a.channel,
              a.status,
              audienceLabel(a.audience_groups, t),
            ].join(" ")
          }
          rowHref={(a) => installationHref(a.slug)}
          createHref={admin ? NEW_ASSISTANT_HREF : undefined}
          createLabel={t("assistants.installations.create")}
          caption={t("assistants.installations.title")}
          empty={
            <>
              <strong className="block">
                {t("assistants.installations.emptyTitle")}
              </strong>
              {t("assistants.installations.empty")}
            </>
          }
          initialSort={{ key: "name", direction: "asc" }}
        />
      )}
      {admin && items.length > 0 && (
        <AssistantDefaults org={org} installations={items} />
      )}
    </div>
  );
}

/** The creation page of an assistant (rule A, ADR 0265): an administrator installs one that an installed
 * plugin ships, then lands on its manage page to bind its sources. */
export function NewInstallation() {
  const { t } = useMessages();
  const { org } = useSession();
  const router = useRouter();
  const admin = useOrgAdmin();
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("assistants.installations.create")}
        eyebrow={t("assistants.installations.title")}
        description={t("assistants.installations.createDescription")}
        actions={
          <Link
            href="/assistants/manage"
            className={buttonClasses("secondary")}
          >
            {t("assistants.detail.allInstallations")}
          </Link>
        }
      />
      {admin ? (
        <>
          <InstallAssistant
            org={org}
            onInstalled={(slug) => router.push(installationHref(slug))}
          />
          <p className="text-sm text-ink-muted">
            {t("assistants.installations.morePlugins")}{" "}
            <Link href="/library/plugins" className="underline">
              {t("assistants.installations.pluginLibrary")}
            </Link>
          </p>
        </>
      ) : (
        <ErrorNote>{t("assistants.installations.adminOnly")}</ErrorNote>
      )}
    </div>
  );
}
