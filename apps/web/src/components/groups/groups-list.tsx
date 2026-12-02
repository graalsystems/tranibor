// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Input,
  Lead,
  ReadState,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { OrgGroup } from "@/lib/types";
import { SourceBadge } from "./source-badge";

/** A group's slug as the API takes it: what a workflow's human actor names. */
export const GROUP_SLUG = /^[a-z][a-z0-9-]{1,62}$/;

/**
 * The organisation's own groups (ADR 0160): each with its source and how many members it holds. Every
 * member of the organisation reads them; the administrator creates `internal` ones here. A group the
 * identity provider pushes (`scim`) is listed too, read-only.
 */
export function GroupsList({
  org,
  canManage,
}: {
  org: string;
  canManage: boolean;
}) {
  const { t } = useMessages();
  const groups = useQuery({
    queryKey: ["org-groups", org],
    queryFn: () => api.orgGroups(org),
  });
  const items = groups.data?.items ?? [];
  return (
    <div className="space-y-4">
      <Lead>
        {t("admin.groups.leadBefore")} (<code>group: release-captains</code>)
        {t("admin.groups.leadAfter", { org })}
      </Lead>
      <ReadState lecture={groups} quoi={t("admin.groups.reading")} />
      {groups.data && items.length === 0 && (
        <Empty title={t("admin.groups.emptyTitle")}>
          {canManage
            ? t("admin.groups.emptyManage")
            : t("admin.groups.emptyRead")}
        </Empty>
      )}
      {items.length > 0 && (
        <Card title={t("admin.groups.title")} padding="sm">
          <Table data-testid="org-groups">
            <THead>
              <TR>
                <TH>{t("admin.groups.group")}</TH>
                <TH>{t("admin.groups.source")}</TH>
                <TH align="right">{t("admin.groups.members")}</TH>
                <TH>{t("admin.groups.description")}</TH>
              </TR>
            </THead>
            <TBody>
              {items.map((group) => (
                <GroupRow key={group.slug} group={group} />
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      {canManage && <NewGroup org={org} />}
    </div>
  );
}

function GroupRow({ group }: { group: OrgGroup }) {
  return (
    <TR data-testid={`group-${group.slug}`}>
      <TD>
        <Link
          href={`/admin/groups/${group.slug}`}
          className="font-medium"
          data-verbatim
        >
          {group.name}
        </Link>
        {group.name !== group.slug && (
          <span
            className="block font-mono text-xs text-ink-muted"
            data-verbatim
          >
            {group.slug}
          </span>
        )}
      </TD>
      <TD>
        <SourceBadge source={group.source} />
      </TD>
      <TD align="right" data-testid="member-count">
        {group.member_count}
      </TD>
      <TD className="text-xs text-ink-muted" data-verbatim>
        {group.description || "—"}
      </TD>
    </TR>
  );
}

/** A new group is empty: its page is where members are added, so the creation leads there. */
function NewGroup({ org }: { org: string }) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wrong = slug !== "" && !GROUP_SLUG.test(slug);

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
          if (GROUP_SLUG.test(slug) && !busy) void create();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
          <Field
            label={t("admin.groups.slug")}
            hint={t("admin.groups.slugHint")}
            error={wrong ? t("admin.groups.slugError") : null}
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
          disabled={!GROUP_SLUG.test(slug) || busy}
        >
          {t("admin.groups.create")}
        </Button>
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}
