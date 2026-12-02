// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { SettingsSection } from "@/components/project-settings/section";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/** Stopping a project, and retiring it. Each asks first, and says what it does. */
export function DangerZoneSection({ slug }: { slug: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const status = project.data?.status;
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["project", slug] });
  return (
    <SettingsSection
      id="danger-zone"
      title={t("project.danger.title")}
      lead={t("project.danger.lead")}
    >
      <Card title={t("project.danger.card")}>
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1">
              <strong>{t("project.danger.suspend")}</strong>{" "}
              {t("project.danger.suspendExplained")}
              {status === "suspended" && (
                <span className="text-warn">
                  {t("project.danger.suspended")}
                </span>
              )}
            </p>
            <ConfirmedGesture
              confirmer={t("project.danger.suspendConfirm")}
              disabled={status !== "active"}
              question={t("project.danger.suspendQuestion", { slug })}
              action={() => api.suspendProject(slug)}
              onDone={() => void refresh()}
            >
              {t("project.danger.suspend")}
            </ConfirmedGesture>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1">
              <strong>{t("project.danger.archive")}</strong>{" "}
              {t("project.danger.archiveExplained")}
              {status === "archived" && (
                <span className="text-warn">
                  {t("project.danger.archived")}
                </span>
              )}
            </p>
            <ConfirmedGesture
              confirmer={t("project.danger.archiveConfirm")}
              tonDuBouton="danger"
              disabled={status === "archived"}
              question={t("project.danger.archiveQuestion", { slug })}
              action={() => api.deleteProject(slug)}
              onDone={() => void refresh()}
            >
              {t("project.danger.archive")}
            </ConfirmedGesture>
          </div>
        </div>
      </Card>
    </SettingsSection>
  );
}
