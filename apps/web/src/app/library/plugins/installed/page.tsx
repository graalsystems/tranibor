// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  InstalledCard,
  OutcomeNote,
  type Outcome,
} from "@/components/plugins/installed-plugin";
import { Empty, ReadState, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { installedOf, isOrgAdmin, notAdmin } from "@/lib/plugins";
import { useSession } from "@/lib/session";

/**
 * Library → Plugins → one installed plugin (rule A, ADR 0265): what the card of the former list held — what
 * it brought, its profiles, its servers and their instances, its upgrade and its uninstall — on a page of its
 * own, opened from a row of the installed plugins. `?name=` names it, as a profile's page is named.
 */
export default function InstalledPluginPage() {
  return (
    <Suspense>
      <InstalledPlugin />
    </Suspense>
  );
}

function InstalledPlugin() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const client = useQueryClient();
  const name = useSearchParams().get("name") ?? "";
  const admin = isOrgAdmin(me, org);
  const installed = useQuery({
    queryKey: ["plugins", org],
    queryFn: () => api.plugins(org),
  });
  const profiles = useQuery({
    queryKey: ["plugin-profiles", org],
    queryFn: () => api.pluginProfiles(org),
  });
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const plugin = installed.data ? installedOf(installed.data.items, name) : undefined;

  async function done(next: Outcome) {
    setOutcome(next);
    await Promise.all(
      [
        "plugins",
        "plugin-sources",
        "plugin-approvals",
        "plugin-profiles",
        "plugin-instances",
        "org-connectors",
      ].map((key) => client.invalidateQueries({ queryKey: [key, org] })),
    );
  }

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={plugin ? `${plugin.name} ${plugin.version}` : name}
        eyebrow={t("assistants.plugins.title")}
        description={t("assistants.plugins.pageDescription")}
        actions={
          <Link href="/library/plugins" className={buttonClasses("secondary")}>
            {t("assistants.plugins.allPlugins")}
          </Link>
        }
      />
      {!admin && (
        <p
          id="plugins-not-admin"
          className="max-w-3xl text-sm text-ink-muted"
          data-testid="plugins-rights"
        >
          {notAdmin()}
        </p>
      )}
      {outcome && <OutcomeNote outcome={outcome} />}
      <ReadState
        lecture={installed}
        quoi={t("assistants.plugins.installedReading")}
      />
      {installed.data &&
        (plugin ? (
          <InstalledCard
            org={org}
            plugin={plugin}
            admin={admin}
            profiles={profiles.data?.items}
            onDone={done}
          />
        ) : (
          <Empty>{t("assistants.plugins.notInstalled", { name })}</Empty>
        ))}
    </div>
  );
}
