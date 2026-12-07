// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { NEW_ASSISTANT_HREF } from "@/components/assistants/installations-list";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Badge,
  Button,
  ErrorNote,
  ReadState,
  buttonClasses,
} from "@/components/ui";
import { assistantsApi, type MyAssistant } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const TONE = {
  ready: "succeeded",
  incomplete: "waiting",
  suspended: "neutral",
} as const;

/** Where a person reads one assistant: its memory, accounts, tasks, inbox and sources. */
function workspaceHref(a: MyAssistant): string {
  return `/assistants/${encodeURIComponent(a.org)}/${encodeURIComponent(a.slug)}`;
}

/** The assistants of my audience, as a table (rule A, ADR 0265): converse with one, or open what it
 * remembers and does for me; a row opens the assistant's page, those who manage an installation get a link
 * to manage it (S63-88), and an administrator creates another on its own page (OR-1204-21). */
export function AssistantsList() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const router = useRouter();
  const assistants = useQuery({
    queryKey: ["my-assistants"],
    queryFn: assistantsApi.myAssistants,
  });
  const [error, setError] = useState<string | null>(null);
  const open = useMutation({
    mutationFn: (a: MyAssistant) =>
      assistantsApi.openConversation(a.org, a.slug),
    onSuccess: (conversation) =>
      router.push(`/ask/${encodeURIComponent(conversation.id)}`),
    onError: (cause) =>
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.list.openFailed"),
      ),
  });
  const items = assistants.data?.items ?? [];
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const columns: DataColumn<MyAssistant>[] = [
    {
      key: "name",
      header: t("assistants.install.assistant"),
      cell: (a) => <span data-verbatim>{a.display_name ?? a.name}</span>,
      sortValue: (a) => a.display_name ?? a.name,
    },
    {
      key: "description",
      header: t("assistants.list.descriptionHeader"),
      cell: (a) => (
        <span className="text-ink-muted">{a.description ?? ""}</span>
      ),
    },
    {
      key: "org",
      header: t("assistants.list.org"),
      cell: (a) => <span data-verbatim>{a.org}</span>,
      sortValue: (a) => a.org,
    },
    {
      key: "status",
      header: t("assistants.list.status"),
      cell: (a) => (
        <Badge tone={TONE[a.status]}>{t(`assistants.status.${a.status}`)}</Badge>
      ),
      sortValue: (a) => a.status,
    },
    {
      key: "actions",
      header: <span className="sr-only">{t("assistants.connectors.actions")}</span>,
      align: "right",
      cell: (a) => (
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            tone="primary"
            size="sm"
            disabled={a.status !== "ready" || open.isPending}
            onClick={() => {
              setError(null);
              open.mutate(a);
            }}
          >
            {t("assistants.list.converse")}
          </Button>
          <Link
            href={workspaceHref(a)}
            className={buttonClasses("secondary", "sm")}
          >
            {t("assistants.list.workspace")}
          </Link>
          {a.can_manage && (
            <Link
              href={`/assistants/manage/${encodeURIComponent(a.slug)}`}
              className={buttonClasses("ghost", "sm")}
            >
              {t("assistants.list.manageOne")}
            </Link>
          )}
        </div>
      ),
    },
  ];
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("assistants.common.assistants")}
        eyebrow={t("assistants.list.eyebrow")}
        description={t("assistants.list.description")}
        actions={
          <>
            <Link href="/ask" className={buttonClasses("secondary")}>
              {t("assistants.list.myConversations")}
            </Link>
            <Link href="/me/event-rules" className={buttonClasses("secondary")}>
              {t("shell.eventRules.title")}
            </Link>
            <Link href="/assistants/manage" className={buttonClasses("ghost")}>
              {t("assistants.list.manage")}
            </Link>
          </>
        }
      />
      <ReadState lecture={assistants} quoi={t("assistants.list.reading")} />
      {error && <ErrorNote>{error}</ErrorNote>}
      {assistants.data && (
        <DataTable
          rows={items}
          columns={columns}
          rowKey={(a) => `${a.org}/${a.slug}`}
          searchText={(a) =>
            [a.org, a.slug, a.name, a.display_name ?? "", a.description ?? "", a.status].join(" ")
          }
          rowHref={workspaceHref}
          createHref={admin ? NEW_ASSISTANT_HREF : undefined}
          createLabel={t("assistants.installations.create")}
          caption={t("assistants.common.assistants")}
          empty={
            <>
              <strong className="block">
                {t("assistants.list.emptyTitle")}
              </strong>
              {t("assistants.list.empty")}
            </>
          }
        />
      )}
    </div>
  );
}
