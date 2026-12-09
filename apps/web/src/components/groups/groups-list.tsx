// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Button,
  Card,
  ErrorNote,
  Field,
  Input,
  Lead,
  ReadState,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { OrgGroup } from "@/lib/types";
import { SourceBadge } from "./source-badge";

/** A group's slug as the API takes it: what a workflow's human actor names. */
export const GROUP_SLUG = /^[a-z][a-z0-9-]{1,62}$/;

/** The page that creates a group (ADR 0265 §4). */
export const NEW_GROUP_HREF = "/admin/groups/new";

/** A group's page. */
export const groupHref = (slug: string) =>
  `/admin/groups/${encodeURIComponent(slug)}`;

/**
 * The organisation's own groups (ADR 0160; OR-1204A-admin-groups, ADR 0265): one row per group — its name, its
 * source, how many members it holds, its description — searchable, sortable, in pages; a row opens the group's
 * page. Every member of the organisation reads them; the administrator creates `internal` ones on a page of
 * their own and deletes the ticked ones after a confirmation. A group the identity provider pushes (`scim`) is
 * listed too, read-only: it cannot be ticked into a deletion.
 */
export function GroupsList({
  org,
  canManage,
}: {
  org: string;
  canManage: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const groups = useQuery({
    queryKey: ["org-groups", org],
    queryFn: () => api.orgGroups(org),
  });
  const items = groups.data?.items ?? [];
  const columns: DataColumn<OrgGroup>[] = [
    {
      key: "group",
      header: t("admin.groups.group"),
      cell: (group) => (
        <span>
          <span data-verbatim>{group.name}</span>
          {group.name !== group.slug && (
            <span
              className="block font-mono text-xs font-normal text-ink-muted"
              data-verbatim
            >
              {group.slug}
            </span>
          )}
        </span>
      ),
      sortValue: (group) => group.name,
    },
    {
      key: "source",
      header: t("admin.groups.source"),
      cell: (group) => <SourceBadge source={group.source} />,
      sortValue: (group) => group.source,
    },
    {
      key: "members",
      header: t("admin.groups.members"),
      align: "right",
      cell: (group) => (
        <span data-testid="member-count">{group.member_count}</span>
      ),
      sortValue: (group) => group.member_count,
    },
    {
      key: "description",
      header: t("admin.groups.description"),
      cell: (group) => (
        <span className="text-xs text-ink-muted" data-verbatim>
          {group.description || "—"}
        </span>
      ),
      sortValue: (group) => group.description,
    },
  ];
  return (
    <div className="space-y-4">
      <Lead>
        {t("admin.groups.leadBefore")} (<code>group: release-captains</code>)
        {t("admin.groups.leadAfter", { org })}
      </Lead>
      {groups.error ? (
        <ErrorNote>{String(groups.error)}</ErrorNote>
      ) : !groups.data ? (
        <ReadState lecture={groups} quoi={t("admin.groups.reading")} />
      ) : (
        <Card title={t("admin.groups.title")}>
          <div data-testid="org-groups">
            <DataTable
              rows={items}
              columns={columns}
              rowKey={(group) => group.slug}
              rowTestId={(group) => `group-${group.slug}`}
              searchText={(group) =>
                [group.slug, group.name, group.description, group.source]
                  .filter(Boolean)
                  .join(" ")
              }
              searchPlaceholder={t("admin.groups.search")}
              rowHref={(group) => groupHref(group.slug)}
              bulkActions={
                canManage
                  ? [
                      {
                        key: "delete",
                        label: t("admin.groups.delete"),
                        tone: "danger",
                        // The identity provider owns its groups: it pushes them again.
                        disabled: (rows) =>
                          rows.some((group) => group.source !== "internal"),
                        confirm: (rows) =>
                          t("admin.groups.deleteQuestion", {
                            n: rows.length,
                            names: rows.map((group) => group.name).join(", "),
                          }),
                        run: async (rows) => {
                          try {
                            for (const group of rows)
                              await api.deleteOrgGroup(org, group.slug);
                          } finally {
                            await client.invalidateQueries({
                              queryKey: ["org-groups", org],
                            });
                          }
                        },
                      },
                    ]
                  : undefined
              }
              createHref={canManage ? NEW_GROUP_HREF : undefined}
              createLabel={t("admin.groups.newTitle")}
              empty={
                <>
                  <span className="block font-medium">
                    {t("admin.groups.emptyTitle")}
                  </span>
                  {canManage
                    ? t("admin.groups.emptyManage")
                    : t("admin.groups.emptyRead")}
                </>
              }
              caption={t("admin.groups.title")}
              initialSort={{ key: "group", direction: "asc" }}
            />
          </div>
        </Card>
      )}
    </div>
  );
}

/**
 * Create a group (ADR 0265 §4): the creation page of the groups' list. A new group is empty: its page is where
 * members are added, so the creation leads there. `new` is refused as a slug: it is this page's address.
 */
export function NewGroup({ org }: { org: string }) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reserved = slug === "new";
  const valid = GROUP_SLUG.test(slug) && !reserved;
  const wrong = slug !== "" && !valid;

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const created = await api.createOrgGroup(org, {
        slug,
        name: name.trim() || slug,
      });
      await client.invalidateQueries({ queryKey: ["org-groups", org] });
      router.push(`/admin/groups/${created.slug}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      setBusy(false);
    }
  }

  return (
    <Card title={t("admin.groups.newTitle")}>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && !busy) void create();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
          <Field
            label={t("admin.groups.slug")}
            hint={t("admin.groups.slugHint")}
            error={
              reserved
                ? t("admin.groups.slugReserved")
                : wrong
                  ? t("admin.groups.slugError")
                  : null
            }
          >
            {(props) => (
              <Input
                {...props}
                value={slug}
                onChange={(event) => setSlug(event.target.value)}
                autoComplete="off"
                placeholder="release-captains"
              />
            )}
          </Field>
          <Field
            label={t("admin.groups.name")}
            hint={t("admin.groups.nameHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={name}
                onChange={(event) => setName(event.target.value)}
                autoComplete="off"
                maxLength={200}
              />
            )}
          </Field>
        </div>
        <Button
          tone="primary"
          type="submit"
          disabled={!valid || busy}
        >
          {t("admin.groups.create")}
        </Button>
        {error && <ErrorNote>{error}</ErrorNote>}
        <p className="text-sm">
          <Link href="/admin/groups">{t("admin.groups.back")}</Link>
        </p>
      </form>
    </Card>
  );
}
