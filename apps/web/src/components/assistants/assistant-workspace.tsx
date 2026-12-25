// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRecordVisit } from "@/lib/use-recents";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { AssistantMemory } from "@/components/assistants/assistant-memory";
import { AssistantTasks } from "@/components/assistants/assistant-tasks";
import { ConnectedAccounts } from "@/components/assistants/connected-accounts";
import { MarkdownView } from "@/components/markdown-view";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Badge,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  buttonClasses,
  tabClasses,
} from "@/components/ui";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  assistantsApi,
  type AssistantNeed,
  type InboxItem,
  type MyAssistant,
} from "@/lib/assistants-api";
import { orgConnectorHref } from "@/lib/connector-link";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";

const TABS = [
  "Memory",
  "Connected accounts",
  "Tasks",
  "Inbox",
  "Sources",
] as const;
type Tab = (typeof TABS)[number];

/** Each tab's label, translated at render. */
const TAB_LABELS: Record<Tab, MessageKey> = {
  Memory: "assistants.workspace.tabMemory",
  "Connected accounts": "assistants.workspace.tabAccounts",
  Tasks: "assistants.workspace.tabTasks",
  Inbox: "assistants.workspace.tabInbox",
  Sources: "assistants.workspace.tabSources",
};

const IDENTITY_LABELS = {
  service: "assistants.workspace.identityService",
  user_exchange: "assistants.workspace.identityExchange",
  user_consent: "assistants.workspace.identityConsent",
} as const satisfies Record<string, MessageKey>;

/** Where those who manage an installation change it: its manage page. */
function manageHref(assistant: MyAssistant): string {
  return `/assistants/manage/${encodeURIComponent(assistant.slug)}`;
}

/** One need's connector: its name, linked to its page when the person may read it, and what keeps a
 * conversation from it (S63-88). */
function NeedConnector({ need }: { need: AssistantNeed }) {
  const { t } = useMessages();
  if (need.bound === false)
    return (
      <p className="text-sm text-ink-muted">
        {t("assistants.workspace.unbound")}
      </p>
    );
  const connector = need.connector;
  if (!connector) return null;
  return (
    <div className="space-y-1 text-sm">
      <p>
        <span className="text-ink-muted">
          {t("assistants.workspace.sourceConnector")}{" "}
        </span>
        {connector.link ? (
          <Link
            href={orgConnectorHref(connector.name)}
            className="font-medium underline"
            data-verbatim
          >
            {connector.name}
          </Link>
        ) : (
          <span className="font-medium" data-verbatim>
            {connector.name}
          </span>
        )}{" "}
        <span className="text-ink-muted">({connector.type})</span>
      </p>
      {!connector.enabled && (
        <p className="text-ink-muted">{t("assistants.workspace.bindingOff")}</p>
      )}
      {!connector.reachable && (
        <p className="text-ink-muted">
          {t("assistants.workspace.unreachable")}
        </p>
      )}
    </div>
  );
}

/** The operations a need uses, each with its access and, once installed, whether it can be called. */
function NeedOperations({ need }: { need: AssistantNeed }) {
  const { t } = useMessages();
  const operations = need.operations ?? [];
  if (operations.length === 0) return null;
  const closed = operations.filter((o) => o.available === false).length;
  const summary =
    operations.length === 1
      ? t("assistants.workspace.operationsOne")
      : t("assistants.workspace.operations", { count: operations.length });
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-ink-muted">
        {summary}
        {closed > 0 &&
          ` · ${t("assistants.workspace.operationsClosed", { count: closed })}`}
      </summary>
      <ul className="mt-1 space-y-0.5">
        {operations.map((o) => (
          <li key={o.name} className="flex flex-wrap items-center gap-2">
            <code className="font-mono text-xs">{o.name}</code>
            <Badge tone={o.access === "write" ? "waiting" : "info"}>
              {o.access}
            </Badge>
            {o.available === false && (
              <span className="text-xs text-ink-muted">
                {o.disabled
                  ? t("assistants.workspace.offForAssistant")
                  : t("assistants.workspace.notCallable")}
              </span>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The sources an assistant can use: which needs it has, which are optional, under whose identity, the
 * connector each is bound to and the operations it uses (S63-88). */
export function AssistantSources({ assistant }: { assistant: MyAssistant }) {
  const { t } = useMessages();
  // Those who manage the installation change its sources and operations on its manage page (OR-1204-21).
  const edit = assistant.can_manage ? (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-sm text-ink-muted">
        {t("assistants.workspace.sourcesEditIntro")}
      </p>
      <Link
        href={`${manageHref(assistant)}#sources`}
        className={buttonClasses("primary", "sm")}
      >
        {t("assistants.workspace.sourcesEdit")}
      </Link>
    </div>
  ) : (
    <p className="text-sm text-ink-muted">
      {t("assistants.workspace.sourcesOwners")}
    </p>
  );
  if ((assistant.needs ?? []).length === 0)
    return (
      <div className="space-y-3">
        {edit}
        <Empty title={t("assistants.workspace.noSourceTitle")}>
          {t("assistants.workspace.noSource")}
        </Empty>
      </div>
    );
  return (
    <div className="space-y-3">
      {edit}
      <ul className="space-y-2">
        {(assistant.needs ?? []).map((n) => (
          <li key={n.need}>
            <Card padding="sm" title={n.need.replaceAll("_", " ")}>
              <div className="space-y-2">
                {n.description && (
                  <p className="text-sm" data-verbatim>
                    {n.description}
                  </p>
                )}
                <NeedConnector need={n} />
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Badge tone={n.required ? "ok" : "neutral"}>
                    {n.required
                      ? t("assistants.workspace.alwaysOn")
                      : t("assistants.workspace.optional")}
                  </Badge>
                  <Badge tone="info">{n.access}</Badge>
                  <span className="text-ink-muted">
                    {t("assistants.workspace.actsAs", {
                      identity: t(IDENTITY_LABELS[n.identity]),
                    })}
                  </span>
                  {n.identity === "user_consent" && (
                    <span className="text-ink-muted">
                      {t("assistants.workspace.turnsOn")}
                    </span>
                  )}
                </div>
                <NeedOperations need={n} />
              </div>
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What the assistant's tasks delivered to me. */
export function AssistantInbox({ slug }: { slug: string }) {
  const { t } = useMessages();
  const inbox = useQuery({
    queryKey: ["my-inbox"],
    queryFn: assistantsApi.inbox,
  });
  const items = (inbox.data?.items ?? []).filter(
    (i) => i.installation === slug,
  );
  return (
    <div className="space-y-3">
      <ReadState
        lecture={inbox}
        quoi={t("assistants.workspace.inboxReading")}
      />
      {inbox.data && items.length === 0 && (
        <Empty title={t("assistants.workspace.inboxEmptyTitle")}>
          {t("assistants.workspace.inboxEmpty")}
        </Empty>
      )}
      {items.map((item) => (
        <InboxCard key={item.id} item={item} />
      ))}
    </div>
  );
}

function InboxCard({ item }: { item: InboxItem }) {
  const text =
    typeof item.content === "string"
      ? item.content
      : item.content === undefined
        ? ""
        : JSON.stringify(item.content, null, 2);
  return (
    <Card
      padding="sm"
      title={item.name}
      verbatimTitle
      eyebrow={`${item.task} · v${item.version} · ${relative(item.created_at)}`}
    >
      {item.media_type.includes("markdown") ? (
        <MarkdownView text={text} />
      ) : (
        <pre className="overflow-x-auto text-xs">{text}</pre>
      )}
    </Card>
  );
}

/** One assistant, for me: what it remembers, my accounts, its tasks, what it delivered, its sources. */
export function AssistantWorkspace({
  org,
  slug,
  initialTab,
}: {
  org: string;
  slug: string;
  /** The tab a link opens (`?tab=Tasks`: the way back from agreeing to a delegation at the provider). */
  initialTab?: string;
}) {
  const { t } = useMessages();
  const mine = useQuery({
    queryKey: ["my-assistants"],
    queryFn: assistantsApi.myAssistants,
  });
  const [tab, setTab] = useState<Tab>(
    // `?tab=tasks` as My space's automations link it (ADR 0348 §8) opens the same tab as `?tab=Tasks`.
    TABS.find((name) => name.toLowerCase() === initialTab?.toLowerCase()) ??
      "Memory",
  );
  const [erased, setErased] = useState<string | null>(null);
  const assistant = (mine.data?.items ?? []).find(
    (a) => a.org === org && a.slug === slug,
  );
  useRecordVisit(
    "assistant",
    `/assistants/${org}/${slug}`,
    assistant?.display_name ?? assistant?.name ?? undefined,
  );
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={assistant?.display_name ?? assistant?.name ?? slug}
        eyebrow={t("assistants.common.assistants")}
        description={assistant?.description ?? undefined}
        actions={
          <>
            {assistant?.can_manage && (
              <Link
                href={manageHref(assistant)}
                className={buttonClasses("primary")}
              >
                {t("assistants.workspace.manage")}
              </Link>
            )}
            <Link href="/assistants" className={buttonClasses("secondary")}>
              {t("assistants.workspace.allAssistants")}
            </Link>
          </>
        }
      />
      <ReadState lecture={mine} quoi={t("assistants.workspace.reading")} />
      {mine.data && !assistant && (
        <ErrorNote>{t("assistants.workspace.unavailable")}</ErrorNote>
      )}
      {assistant && (
        <>
          <div role="tablist" className="flex gap-4 border-b border-line">
            {TABS.map((name) => (
              <button
                key={name}
                role="tab"
                aria-selected={tab === name}
                className={tabClasses(tab === name)}
                onClick={() => setTab(name)}
              >
                {t(TAB_LABELS[name])}
              </button>
            ))}
          </div>
          {tab === "Memory" && (
            <div className="space-y-4">
              <AssistantMemory
                org={org}
                slug={slug}
                spaces={(assistant.memory_spaces ?? []).map((s) => s.name)}
              />
              <ConfirmedGesture
                question={t("assistants.workspace.eraseQuestion")}
                confirmer={t("assistants.workspace.eraseConfirm")}
                action={async () => {
                  const done = await assistantsApi.eraseMyData(org, slug);
                  setErased(
                    t("assistants.workspace.erased", {
                      conversations: done.conversations,
                      facts: done.memory_facts,
                      artifacts: done.others?.artifacts ?? 0,
                      // Copies belong to no assistant: the person's, whichever one is asked (ADR 0295 §14).
                      copies: done.others?.artifact_copies ?? 0,
                    }),
                  );
                }}
              >
                {t("assistants.workspace.erase")}
              </ConfirmedGesture>
              {erased && <p className="text-sm text-ink-muted">{erased}</p>}
            </div>
          )}
          {tab === "Connected accounts" && <ConnectedAccounts org={org} />}
          {tab === "Tasks" && (
            <AssistantTasks
              org={org}
              slug={slug}
              tasks={assistant.tasks ?? []}
            />
          )}
          {tab === "Inbox" && <AssistantInbox slug={slug} />}
          {tab === "Sources" && <AssistantSources assistant={assistant} />}
        </>
      )}
    </div>
  );
}
