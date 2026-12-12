// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import {
  AdditiveRolesNote,
  PROJECT_ROLES,
  ROLE_LABEL_KEYS,
  peopleOf,
  rank,
  type Person,
  type Role,
} from "@/components/members";
import { memberHref } from "@/components/org-members-list";
import { Badge, Card, ErrorNote, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useMemberPages } from "@/lib/member-pages";
import { useSession } from "@/lib/session";
import type { Membership } from "@/lib/types";

/** A person on a project's page: the role is the project's. */
type ProjectMember = Person & { role: Role | null };

/** An organisation administrator, or an owner of this project: both manage its members (S30-06). */
export function managesProject(
  memberships: readonly Membership[],
  org: string,
  project: string,
): boolean {
  return memberships.some(
    (m) =>
      m.org === org &&
      ((!m.project_slug && m.role === "org_admin") ||
        (m.project_slug === project && m.role === "project_owner")),
  );
}

/** The page that invites someone to the project (rule A, ADR 0265 §4). */
export function inviteHref(project: string): string {
  return `/p/${encodeURIComponent(project)}/members/new`;
}

/**
 * A project's members (S30-06; rule A, ADR 0265): one read-only row per person — e-mail, last name,
 * first name, project role, last sign-in, active or not — searchable, sortable, in pages; a row opens the
 * member's page. Whoever manages the project ticks people to give them another project role or to remove
 * them from it, each confirmed first and each refusal named, and invites someone on
 * `/p/<slug>/members/new`. Every page of the memberships is read before the table (ADR 0265 §6).
 */
export function MembersTable({ project }: { project: string }) {
  const { org, me } = useSession();
  const { t } = useMessages();
  const label = (role: Role) => t(ROLE_LABEL_KEYS[role]);
  const client = useQueryClient();
  const members = useMemberPages(org, { project });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = members;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);
  const [newRole, setNewRole] = useState<Role>("contributor");
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const canManage = managesProject(me?.memberships ?? [], org, project);
  const self = (person: Person) =>
    Boolean(me?.email && person.email === me.email);

  const people: ProjectMember[] = peopleOf(members.rows)
    .map((person) => ({
      ...person,
      role: person.projects.find((p) => p.slug === project)?.role ?? null,
    }))
    .filter((person) => person.userId && person.role != null);

  async function settle(result: BulkOutcome) {
    setOutcome(result);
    await client.invalidateQueries({ queryKey: ["members", org] });
  }
  const emails = (rows: ProjectMember[]) => rows.map((p) => p.email).join(", ");

  const bulkActions: BulkAction<ProjectMember>[] = [
    {
      key: "role",
      label: t("partsB.membersTable.giveRole"),
      disabled: (rows) => rows.every((p) => p.role === newRole),
      confirm: (rows) => {
        const lowering = rows.some(
          (p) => self(p) && p.role != null && rank(newRole) < rank(p.role),
        );
        return (
          <>
            {t("partsB.membersTable.giveRoleQuestion", {
              n: rows.length,
              role: label(newRole),
              project,
              emails: emails(rows),
            })}
            {lowering && (
              <strong className="mt-1 block text-danger-text">
                {t("partsB.membersTable.lowersYou", { role: label(newRole) })}
              </strong>
            )}
          </>
        );
      },
      run: async (rows) => {
        setOutcome(null);
        await settle(
          await onEach(
            rows.filter((p) => p.role !== newRole),
            (p) => p.email,
            (p) =>
              api.addMember(org, {
                email: p.email,
                role: newRole,
                project_slug: project,
              }),
          ),
        );
      },
    },
    {
      key: "remove",
      label: t("partsB.membersTable.removeFromProject"),
      tone: "danger",
      confirm: (rows) =>
        t("partsB.membersTable.removeQuestion", {
          n: rows.length,
          project,
          emails: emails(rows),
        }),
      run: async (rows) => {
        setOutcome(null);
        await settle(
          await onEach(
            rows,
            (p) => p.email,
            (p) => api.removeMember(org, p.userId, project),
          ),
        );
      },
    },
  ];

  const dash = <span className="text-ink-muted">—</span>;
  const columns: DataColumn<ProjectMember>[] = [
    {
      key: "email",
      header: t("partsB.membersList.col.email"),
      cell: (p) => <span data-verbatim>{p.email}</span>,
      sortValue: (p) => p.email,
    },
    {
      key: "familyName",
      header: t("partsB.membersList.col.familyName"),
      cell: (p) =>
        p.familyName ? <span data-verbatim>{p.familyName}</span> : dash,
      sortValue: (p) => p.familyName,
    },
    {
      key: "givenName",
      header: t("partsB.membersList.col.givenName"),
      cell: (p) =>
        p.givenName ? <span data-verbatim>{p.givenName}</span> : dash,
      sortValue: (p) => p.givenName,
    },
    {
      key: "role",
      header: t("partsB.membersTable.col.projectRole"),
      cell: (p) => (p.role ? label(p.role) : dash),
      sortValue: (p) => (p.role ? rank(p.role) : null),
    },
    {
      key: "lastLogin",
      header: t("partsB.membersList.col.lastLogin"),
      cell: (p) =>
        p.lastLoginAt ? (
          <span title={shortDate(p.lastLoginAt)}>
            {relative(p.lastLoginAt)}
          </span>
        ) : p.active === false ? (
          <span className="text-ink-muted">
            {t("partsB.membersList.never")}
          </span>
        ) : (
          dash
        ),
      sortValue: (p) => p.lastLoginAt,
    },
    {
      key: "active",
      header: t("partsB.membersList.col.active"),
      cell: (p) =>
        p.active == null ? (
          dash
        ) : p.active ? (
          <Badge tone="ok" variant="soft">
            {t("partsB.membersList.active")}
          </Badge>
        ) : (
          <Badge
            tone="neutral"
            variant="soft"
            title={t("partsB.membersList.invitedTitle")}
          >
            {t("partsB.membersList.invited")}
          </Badge>
        ),
      sortValue: (p) => (p.active == null ? null : p.active ? 1 : 0),
    },
  ];

  return (
    <Card title={t("partsB.membersTable.titleProject")}>
      <div className="space-y-4">
        <AdditiveRolesNote />
        {members.error ? (
          <ErrorNote>{String(members.error)}</ErrorNote>
        ) : !members.data ? (
          <ReadState
            lecture={members}
            quoi={t("partsB.membersTable.readWhat")}
          />
        ) : hasNextPage ? (
          // The next pages are on their way: the table waits for the whole list (ADR 0265 §6).
          <p className="text-sm text-ink-muted" role="status">
            {t("partsB.ui.reading", {
              what: t("partsB.membersTable.readWhat"),
            })}
          </p>
        ) : (
          <div className="space-y-3" data-testid="members">
            {outcome && (
              <BulkOutcomeNote outcome={outcome} testId="members-outcome" />
            )}
            <DataTable
              rows={people}
              columns={columns}
              rowKey={(p) => p.userId}
              searchText={(p) =>
                [
                  p.userId,
                  p.email,
                  p.givenName,
                  p.familyName,
                  p.displayName,
                  p.role ? label(p.role) : "",
                ]
                  .filter(Boolean)
                  .join(" ")
              }
              searchPlaceholder={t("partsB.membersList.search")}
              rowHref={(p) => memberHref(p.userId)}
              bulkActions={canManage ? bulkActions : undefined}
              createHref={canManage ? inviteHref(project) : undefined}
              createLabel={t("partsB.membersList.invite")}
              empty={t("partsB.membersTable.empty")}
              caption={t("partsB.membersTable.titleProject")}
              initialSort={{ key: "email", direction: "asc" }}
              toolbar={
                canManage ? (
                  <label className="flex items-center gap-2">
                    <span className="text-xs text-ink-muted">
                      {t("partsB.membersTable.newRole")}
                    </span>
                    <Select
                      value={newRole}
                      onChange={(event) =>
                        setNewRole(event.target.value as Role)
                      }
                      className="w-auto"
                    >
                      {PROJECT_ROLES.map((role) => (
                        <option key={role} value={role}>
                          {label(role)}
                        </option>
                      ))}
                    </Select>
                  </label>
                ) : undefined
              }
            />
          </div>
        )}
      </div>
    </Card>
  );
}
