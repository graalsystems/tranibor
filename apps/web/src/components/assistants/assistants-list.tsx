// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  buttonClasses,
} from "@/components/ui";
import { assistantsApi, type MyAssistant } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

const TONE = {
  ready: "succeeded",
  incomplete: "waiting",
  suspended: "neutral",
} as const;

/** Where a person reads one assistant: its memory, accounts, tasks, inbox and sources. */
function workspaceHref(a: MyAssistant): string {
  return `/assistants/${encodeURIComponent(a.org)}/${encodeURIComponent(a.slug)}`;
}

/** The assistants of my audience: converse with one, or open what it remembers and does for me; the title
 * opens the assistant's page, and those who manage an installation get a link to manage it (S63-88). */
export function AssistantsList() {
  const { t } = useMessages();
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
            <Link href="/assistants/manage" className={buttonClasses("ghost")}>
              {t("assistants.list.manage")}
            </Link>
          </>
        }
      />
      <ReadState lecture={assistants} quoi={t("assistants.list.reading")} />
      {error && <ErrorNote>{error}</ErrorNote>}
      {assistants.data && items.length === 0 && (
        <Empty title={t("assistants.list.emptyTitle")}>
          {t("assistants.list.empty")}
        </Empty>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {items.map((a) => (
          <Card
            key={`${a.org}/${a.slug}`}
            title={
              <h2
                className="text-sm font-semibold text-ink"
                data-verbatim
              >
                <Link
                  href={workspaceHref(a)}
                  className="hover:underline"
                >
                  {a.display_name ?? a.name}
                </Link>
              </h2>
            }
            action={
              a.can_manage ? (
                <Link
                  href={`/assistants/manage/${encodeURIComponent(a.slug)}`}
                  className="text-sm text-ink-muted underline"
                >
                  {t("assistants.list.manageOne")}
                </Link>
              ) : undefined
            }
          >
            <div className="space-y-3">
              <Badge tone={TONE[a.status]}>
                {t(`assistants.status.${a.status}`)}
              </Badge>
              {a.description && (
                <p className="text-sm text-ink-muted">{a.description}</p>
              )}
              <div className="flex flex-wrap gap-2">
                <Button
                  tone="primary"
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
                  className={buttonClasses("secondary")}
                >
                  {t("assistants.list.workspace")}
                </Link>
              </div>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
