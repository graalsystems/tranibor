// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { peopleOf, type Person } from "@/components/members";
import { Card, ErrorNote } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useMemberPages } from "@/lib/member-pages";
import {
  canKeepToMembers,
  canWriteProject,
  hasProjectRole,
} from "@/lib/memberships";
import { useSession } from "@/lib/session";

/** The sentence for a refusal of the mark. The server's own words stay under "Details". */
export function refusalKey(cause: unknown): MessageKey {
  if (cause instanceof ApiError && cause.problem.code === "no_role_of_your_own")
    return "project.confidential.needsOwnRole";
  if (cause instanceof ApiError && cause.status === 403)
    return "project.confidential.forbidden";
  return "project.confidential.failed";
}

/** Who has a role on the project, and who reaches it by their role on the organisation alone. */
export function accessOf(people: Person[], slug: string) {
  const keep = people.filter((p) => p.projects.some((r) => r.slug === slug));
  const organisationOnly = people.filter(
    (p) => !keep.includes(p) && p.orgRole !== null && p.orgRole !== "member",
  );
  return { keep, organisationOnly };
}

/**
 * The switch that keeps a project to its own members (ADR 0372). Shown to those the API lets change it: the
 * right to change the project's settings and a role of their own on it. Someone with the first and not the
 * second reads how to get it. Nothing changes before the confirmation, which names who keeps access and who
 * loses it.
 */
export function ConfidentialCard({ slug }: { slug: string }) {
  const { org, me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const hint = useId();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const [asking, setAsking] = useState(false);
  const [refusal, setRefusal] = useState<MessageKey>(
    "project.confidential.failed",
  );
  if (!project.data) return null;
  const confidential = project.data.confidential === true;
  const memberships = me?.memberships ?? [];
  const allowed = canKeepToMembers(memberships, org, slug, confidential);
  const needsRole =
    !hasProjectRole(memberships, org, slug) &&
    canWriteProject(memberships, org, slug, confidential);
  if (!allowed && !needsRole) return null;

  async function change() {
    try {
      await api.updateProject(slug, { confidential: !confidential });
    } catch (cause) {
      setRefusal(refusalKey(cause));
      throw cause;
    }
    await Promise.all([
      client.invalidateQueries({ queryKey: ["project", slug] }),
      client.invalidateQueries({ queryKey: ["projects", org] }),
    ]);
  }

  return (
    <Card title={t("project.confidential.title")}>
      <div className="space-y-2 text-sm" data-testid="confidential-card">
        {allowed ? (
          <label className="flex min-h-11 items-center gap-2 font-medium">
            <input
              type="checkbox"
              role="switch"
              className="size-4 shrink-0"
              aria-describedby={hint}
              checked={confidential}
              onChange={() => setAsking(true)}
            />
            {t("project.confidential.switch")}
          </label>
        ) : (
          <p>{t("project.confidential.needsOwnRole")}</p>
        )}
        <p id={hint} className="text-ink-muted">
          {t("project.confidential.lead")}
        </p>
      </div>
      {allowed && (
        <ConfirmDialog
          open={asking}
          title={t(
            confidential
              ? "project.confidential.openTitle"
              : "project.confidential.keepTitle",
            { name: project.data.name },
          )}
          confirm={t(
            confidential
              ? "project.confidential.openConfirm"
              : "project.confidential.keepConfirm",
          )}
          cancel={t("project.confidential.cancel")}
          failed={t(refusal)}
          action={change}
          onClose={() => setAsking(false)}
        >
          {asking && (
            <Consequences
              org={org}
              slug={slug}
              opening={confidential}
              // Without a role on the organisation, the API names only the members of one's own projects.
              readsOrganisation={memberships.some(
                (m) => m.org === org && !m.project_slug,
              )}
            />
          )}
        </ConfirmDialog>
      )}
    </Card>
  );
}

/** What the change means, by name: every page of the memberships is read before anyone is counted. */
function Consequences({
  org,
  slug,
  opening,
  readsOrganisation,
}: {
  org: string;
  slug: string;
  opening: boolean;
  readsOrganisation: boolean;
}) {
  const { t } = useMessages();
  const members = useMemberPages(org);
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = members;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  if (members.error) return <ErrorNote>{t("project.confidential.noList")}</ErrorNote>;
  if (!members.data || hasNextPage)
    return <p role="status">{t("project.confidential.reading")}</p>;
  const { keep, organisationOnly } = accessOf(peopleOf(members.rows), slug);
  return (
    <div className="space-y-3" data-testid="confidential-consequences">
      <Names
        title={t(
          opening
            ? "project.confidential.alreadyIn"
            : "project.confidential.keeps",
          { n: keep.length },
        )}
        people={keep}
      />
      {readsOrganisation ? (
        <Names
          title={t(
            opening
              ? "project.confidential.regains"
              : "project.confidential.loses",
            { n: organisationOnly.length },
          )}
          people={organisationOnly}
        />
      ) : (
        <p>
          {t(
            opening
              ? "project.confidential.regainsUnnamed"
              : "project.confidential.losesUnnamed",
          )}
        </p>
      )}
      {!opening && <p>{t("project.confidential.administrators")}</p>}
    </div>
  );
}

function Names({ title, people }: { title: string; people: Person[] }) {
  const id = useId();
  return (
    <div>
      <p id={id} className="font-medium text-ink">
        {title}
      </p>
      {people.length > 0 && (
        <ul aria-labelledby={id} className="break-words">
          {people.map((p) => (
            <li key={p.userId || p.email} data-verbatim>
              {p.displayName && p.displayName !== p.email
                ? `${p.displayName} (${p.email})`
                : p.email}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
