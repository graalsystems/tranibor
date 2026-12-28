// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import type { Person } from "@/components/members";
import { useAllProjects } from "@/lib/all-projects";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * For an organisation administrator only (ADR 0372 §3): the projects that have members and that the
 * administrator's own list of projects does not hold. Every other project is in that list for them, so these
 * are confidential projects they have no role on. The API names them by their members' rows alone, hence the
 * slug and no name; and one with no member left is not named at all.
 */
export function ConfidentialWithoutRole({
  org,
  people,
}: {
  org: string;
  people: Person[];
}) {
  const { me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const projects = useAllProjects(org);
  const [said, setSaid] = useState<string | null>(null);
  if (!projects.data || !me) return null;
  const listed = new Set(projects.data.map((p) => p.slug));
  const mine = new Set(
    me.memberships
      .filter((m) => m.org === org && m.project_slug)
      .map((m) => m.project_slug),
  );
  const closed = [
    ...new Set(people.flatMap((p) => p.projects.map((r) => r.slug))),
  ]
    .filter((slug) => !listed.has(slug) && !mine.has(slug))
    .sort((a, b) => a.localeCompare(b));
  if (closed.length === 0 && !said) return null;
  return (
    <section
      aria-label={t("admin.confidential.title")}
      className="space-y-2 rounded-md border border-line p-3 text-sm"
      data-testid="confidential-without-role"
    >
      {closed.length > 0 && (
        <>
          <p className="font-medium">{t("admin.confidential.title")}</p>
          <p className="max-w-3xl text-ink-muted">{t("admin.confidential.lead")}</p>
          <ul className="space-y-2">
            {closed.map((slug) => (
              <li key={slug} className="flex flex-wrap items-center gap-2">
                <code data-verbatim>{slug}</code>
                <ConfirmedGesture
                  ton="primary"
                  question={t("admin.confidential.question", { project: slug })}
                  confirmer={t("admin.confidential.confirm", { project: slug })}
                  action={async () => {
                    await api.addMember(org, {
                      email: me.email,
                      role: "viewer",
                      project_slug: slug,
                    });
                    setSaid(t("admin.confidential.done", { project: slug }));
                    await Promise.all(
                      [["me"], ["members", org], ["projects", org]].map((queryKey) =>
                        client.invalidateQueries({ queryKey }),
                      ),
                    );
                  }}
                >
                  {t("admin.confidential.take", { project: slug })}
                </ConfirmedGesture>
              </li>
            ))}
          </ul>
        </>
      )}
      {said && <p role="status">{said}</p>}
    </section>
  );
}
