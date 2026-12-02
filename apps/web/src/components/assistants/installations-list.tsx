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
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, Card, Empty, ReadState, buttonClasses } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const STATUS_TONE = {
  ready: "succeeded",
  incomplete: "waiting",
  suspended: "neutral",
} as const;

/** The installations an owner manages, and (administrators) the form to install another. */
export function InstallationsList() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const router = useRouter();
  const installations = useQuery({
    queryKey: ["installations", org],
    queryFn: () => assistantsApi.installations(org),
  });
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const items = installations.data?.items ?? [];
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
      {installations.data && items.length === 0 && (
        <Empty title={t("assistants.installations.emptyTitle")}>
          {t("assistants.installations.empty")}
        </Empty>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {items.map((a) => (
          <Card
            key={a.slug}
            title={a.display_name ?? a.assistant_name}
            verbatimTitle
            interactive
          >
            <div className="flex items-center justify-between gap-3 text-sm">
              <span className="text-ink-muted">
                {a.plugin} {a.plugin_version} · {a.channel}
              </span>
              <Badge tone={STATUS_TONE[a.status]}>
                {t(`assistants.status.${a.status}`)}
              </Badge>
            </div>
            <p className="mt-2 text-sm text-ink-muted">
              {t("assistants.installations.audience", {
                audience: audienceLabel(a.audience_groups, t),
              })}
            </p>
            <Link
              href={`/assistants/manage/${encodeURIComponent(a.slug)}`}
              className={buttonClasses("secondary", "sm", "mt-3")}
            >
              {t("assistants.installations.open")}
            </Link>
          </Card>
        ))}
      </div>
      {admin && items.length > 0 && (
        <AssistantDefaults org={org} installations={items} />
      )}
      {admin && (
        <InstallAssistant
          org={org}
          onInstalled={(slug) =>
            router.push(`/assistants/manage/${encodeURIComponent(slug)}`)
          }
        />
      )}
    </div>
  );
}
