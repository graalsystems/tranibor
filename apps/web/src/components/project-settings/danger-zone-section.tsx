// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { SettingsSection } from "@/components/project-settings/section";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/**
 * Stopping a project, retiring it, and deleting it for good (ADR 0313). Each asks first, and says what it does;
 * deleting also asks for the slug typed out, and is offered only once the project is archived.
 */
export function DangerZoneSection({ slug }: { slug: string }) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  // What erasing left outside the platform (the answer's `left_in_place`); none, and the page leaves at once.
  const [left, setLeft] = useState<string[] | null>(null);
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
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1">
              <strong>{t("project.danger.erase")}</strong>{" "}
              {t("project.danger.eraseExplained")}
            </p>
            <ConfirmedGesture
              confirmer={t("project.danger.eraseConfirm")}
              tonDuBouton="danger"
              disabled={status !== "archived"}
              question={t("project.danger.eraseQuestion", { slug })}
              reason={{
                label: t("project.danger.eraseType", { slug }),
                required: true,
                accepts: (typed) => typed.trim() === slug,
              }}
              action={async (typed) => {
                const erased = await api.eraseProject(slug, typed.trim());
                await client.invalidateQueries({ queryKey: ["projects"] });
                client.removeQueries({ queryKey: ["project", slug] });
                if (erased.left_in_place.length > 0) setLeft(erased.left_in_place);
                else router.push("/projects");
              }}
            >
              {t("project.danger.erase")}
            </ConfirmedGesture>
          </div>
          {left && (
            <p role="status" className="text-ink-muted" data-testid="project-erased">
              {t("project.danger.erasedLeft", { left: left.join(" · ") })}{" "}
              <Link href="/projects" className="underline">
                {t("shell.home.title")}
              </Link>
            </p>
          )}
        </div>
      </Card>
    </SettingsSection>
  );
}
