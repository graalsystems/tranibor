// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect } from "react";
import { ConfidentialWithoutRole } from "@/components/confidential-without-role";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  AdditiveRolesNote,
  ROLE_LABEL_KEYS,
  peopleOf,
  type Person,
} from "@/components/members";
import { Badge, Card, ErrorNote, ReadState } from "@/components/ui";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useMemberPages } from "@/lib/member-pages";

/** The page a member's row opens (ADR 0162). */
export function memberHref(userId: string): string {
  return `/admin/members/${encodeURIComponent(userId)}`;
}

/**
 * The organisation's members (OR-1204-14, ADR 0265): one read-only row per person — id, last name, first
 * name, e-mail, organisation role, last sign-in, active or not — searchable, sortable, in pages. A row opens
 * the member's page, where their role, their linked accounts and their removal are; inviting someone opens
 * `/admin/members/new`. The API pages the memberships (ADR 0206): every page is read before the table,
 * as ADR 0265 §6 says, so a person whose memberships straddle two pages is still one row.
 *
 * The last sign-in and the active state are an administrator's to read (ADR 0162): anyone else sees "—".
 */
export function OrgMembersList({
  org,
  canInvite,
}: {
  org: string;
  canInvite: boolean;
}) {
  const { t } = useMessages();
  const members = useMemberPages(org);
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = members;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const people = peopleOf(members.rows).filter((p) => p.userId);
  const dash = <span className="text-ink-muted">—</span>;
  const columns: DataColumn<Person>[] = [
    {
      key: "id",
      header: t("partsB.membersList.col.id"),
      cell: (p) => (
        <span className="font-mono text-xs" title={p.userId} data-verbatim>
          {p.userId.slice(0, 8)}
        </span>
      ),
      sortValue: (p) => p.userId,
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
      key: "email",
      header: t("partsB.membersList.col.email"),
      cell: (p) => <span data-verbatim>{p.email}</span>,
      sortValue: (p) => p.email,
    },
    {
      key: "role",
      header: t("partsB.membersList.col.role"),
      cell: (p) =>
        p.orgRole ? (
          t(ROLE_LABEL_KEYS[p.orgRole])
        ) : (
          <span
            className="text-ink-muted"
            title={p.projects.map((r) => r.slug).join(", ")}
          >
            {t("partsB.membersList.projectsOnly", { n: p.projects.length })}
          </span>
        ),
      sortValue: (p) => (p.orgRole ? t(ROLE_LABEL_KEYS[p.orgRole]) : null),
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
          <span className="text-ink-muted">{t("partsB.membersList.never")}</span>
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
    <Card title={t("partsB.membersTable.titleOrg", { org })}>
      <div className="space-y-4">
        <AdditiveRolesNote />
        {canInvite && members.data && !hasNextPage && (
          <ConfidentialWithoutRole org={org} people={people} />
        )}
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
          <div data-testid="members">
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
                  p.orgRole ? t(ROLE_LABEL_KEYS[p.orgRole]) : "",
                ]
                  .filter(Boolean)
                  .join(" ")
              }
              searchPlaceholder={t("partsB.membersList.search")}
              rowHref={(p) => memberHref(p.userId)}
              createHref={canInvite ? "/admin/members/new" : undefined}
              createLabel={t("partsB.membersList.invite")}
              empty={t("partsB.membersTable.empty")}
              caption={t("partsB.membersTable.titleOrg", { org })}
              initialSort={{ key: "email", direction: "asc" }}
            />
          </div>
        )}
      </div>
    </Card>
  );
}
