// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ActivityView } from "@/components/activity/activity-view";
import { OrgPageHeader } from "@/components/org-page-header";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * What is running in the organisation, and what has just finished (S64-06, ADR 0142 §1). The whole
 * organisation by default; `?project=<slug>` narrows it to one project, `?assistant=<installation id>`
 * to one assistant's conversation turns (S64-09d).
 */
function Activity() {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const params = useSearchParams();
  const project = params.get("project");
  const assistant = params.get("assistant");
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("shell.activityPage.title")}
        eyebrow={t("shell.activityPage.eyebrow")}
        description={t("shell.activityPage.description")}
      />
      <label className="block space-y-1 text-xs text-ink-muted">
        <span>{t("shell.scope.label")}</span>
        <ProjectPicker
          org={org}
          aria-label={t("shell.scope.label")}
          emptyLabel={t("shell.scope.wholeOrg")}
          className="w-64"
          value={project ?? ""}
          onChange={(slug) =>
            router.replace(
              slug ? `/activity?project=${encodeURIComponent(slug)}` : "/activity",
            )
          }
        />
      </label>
      <ActivityView
        key={`${project ?? ""}|${assistant ?? ""}`}
        org={org}
        project={project}
        assistant={assistant}
      />
    </div>
  );
}

export default function ActivityPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("shell.activityPage.reading")}</Empty>}>
      <Activity />
    </Suspense>
  );
}
