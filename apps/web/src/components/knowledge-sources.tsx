// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Fragment, useState, type ReactNode } from "react";
import {
  BookOpen,
  Cloud,
  Database,
  GitBranch,
  Globe,
  Plus,
  type LucideIcon,
} from "lucide-react";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import {
  Badge,
  Card,
  Disclosure,
  ErrorNote,
  Input,
  LEGENDE,
  Select,
  Textarea,
  buttonClasses,
} from "@/components/ui";
import { connectorTarget, sourceTarget } from "@/lib/procedures";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { RefreshFields } from "@/components/knowledge-refresh";
import {
  CONNECTED_KINDS,
  connectorKindOf,
  CREDENTIAL_HEADER,
  draftOf,
  firstUsableKind,
  githubAppHelp,
  githubAppLabel,
  githubAppOffered,
  headersOf,
  nextSyncLabel,
  refreshBody,
  refreshLabel,
  servesSource,
  sourceConfig,
  sourceState,
  syncSummary,
  truncationsOf,
  type RefreshDraft,
  type SourceKind,
} from "@/lib/knowledge";
import { orgConnectorHref } from "@/lib/connector-link";
import { isOrgAdmin } from "@/lib/plugins";
import type { KnowledgeSource } from "@/lib/types";

type Kind = SourceKind;
const CONNECTED: Kind[] = CONNECTED_KINDS;
const KIND: Record<Kind, MessageKey> = {
  sharepoint: "partsA.knowledgeSources.kind.sharepoint",
  confluence: "partsA.knowledgeSources.kind.confluence",
  web: "partsA.knowledgeSources.kind.web",
  git: "partsA.knowledgeSources.kind.git",
  mcp: "partsA.knowledgeSources.kind.mcp",
};
const KIND_OPTION: Record<Kind, MessageKey> = {
  sharepoint: "partsA.knowledgeSources.kind.sharepoint",
  confluence: "partsA.knowledgeSources.kind.confluence",
  web: "partsA.knowledgeSources.option.web",
  git: "partsA.knowledgeSources.option.git",
  mcp: "partsA.knowledgeSources.option.mcp",
};
const KIND_ICON: Record<Kind, LucideIcon> = {
  sharepoint: Cloud,
  confluence: BookOpen,
  web: Globe,
  git: GitBranch,
  mcp: Database,
};
/** How the "no connector yet" note names what an administrator must declare, and where. */
const CONNECTOR_NEEDED: Partial<Record<Kind, { what: string; type: string }>> =
  {
    sharepoint: { what: "SharePoint", type: "documents/sharepoint" },
    confluence: { what: "Confluence", type: "documents/confluence" },
    mcp: { what: "MCP", type: "mcp/mcp" },
  };
/** Kinds that read anonymously, or through a connector holding a credential when the material is private. */
const OPTIONALLY_CONNECTED: Kind[] = ["web", "git"];
const EMPTY_FIELDS = {
  name: "",
  connector: "",
  site: "",
  folder: "",
  space: "",
  pageId: "",
  url: "",
  exclude: "",
  depth: "2",
  maxPages: "50",
  ref: "main",
  paths: "*.md",
  headers: "",
  uriPrefix: "",
  mimeTypes: "",
};

/**
 * A translated sentence whose `{name}` placeholders are elements (a `<code>`, a `<strong>`): `t` leaves a
 * placeholder it was given no value for as it is, and this puts the element in its place.
 */
function withMarkup(
  text: string,
  parts: Record<string, ReactNode>,
): ReactNode[] {
  return text.split(/(\{\w+\})/).map((piece, index) => {
    const name = /^\{(\w+)\}$/.exec(piece)?.[1];
    return name !== undefined && name in parts ? (
      <Fragment key={index}>{parts[name]}</Fragment>
    ) : (
      piece
    );
  });
}

/** A control with its name above it, for the fields a placeholder alone would leave unnamed once filled. */
function Labelled({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <label className={`flex flex-col gap-1 ${className ?? ""}`}>
      <span className={LEGENDE}>{label}</span>
      {children}
    </label>
  );
}

/**
 * The connector a source syncs through, next to it (owner review of 2026-10-28): a link to its card in
 * Administration → Installed connectors. A member who cannot read the organisation's connectors still
 * sees its name; one that no longer exists says so; a source without one says what it reads instead.
 */
function SourceConnector({
  org,
  source,
}: {
  org: string;
  source: KnowledgeSource;
}) {
  const name = source.connector;
  const { t } = useMessages();
  // Found by name on the server (ADR 0206), never by looking through a partial list.
  const lookup = useQuery({
    queryKey: ["org-connectors", org, "named", name],
    queryFn: () => api.orgConnectors(org, { q: name ?? undefined, limit: 200 }),
    select: (page) => page.items,
    enabled: !!name,
  });
  const known = lookup.data;
  const unreadable = lookup.isError;
  if (!name && source.config?.github_app === true) {
    return (
      <span
        className="text-xs text-ink-muted"
        data-testid={`source-connector-${source.id}`}
      >
        {t("partsA.knowledgeSources.githubApp")}
      </span>
    );
  }
  if (!name) {
    const what =
      source.kind === "web"
        ? t("partsA.knowledgeSources.publicWeb")
        : t("partsA.knowledgeSources.publicRepository");
    return (
      <span
        className="text-xs text-ink-muted"
        data-testid={`source-connector-${source.id}`}
      >
        {t("partsA.knowledgeSources.noConnector", { what })}
      </span>
    );
  }
  const connector = known?.find((c) => c.name === name);
  return (
    <span className="text-xs" data-testid={`source-connector-${source.id}`}>
      {t("partsA.knowledgeSources.viaConnector")}{" "}
      {unreadable ? (
        <strong
          data-verbatim
          title={t("partsA.knowledgeSources.connectorUnreadable")}
        >
          {name}
        </strong>
      ) : (
        <Link
          href={orgConnectorHref(name)}
          className="font-medium underline"
          data-verbatim
        >
          {name}
        </Link>
      )}
      {connector && <span className="text-ink-muted"> ({connector.type})</span>}
      {known && !connector && (
        <span className="text-danger-text">
          {" "}
          {t("partsA.knowledgeSources.noLongerDeclared")}
        </span>
      )}
    </span>
  );
}

/**
 * Where a knowledge base's documents are synced from (S33-04): SharePoint or OneDrive through the
 * organisation's `documents` connector (Graph, `Sites.Selected`), a Confluence Cloud space or page tree (S39-20, same kind of connector), an https site, a git repository.
 * The sources come first, each a row with its state in colour (up to date, syncing, failed with its
 * error, never synced) and its gestures; adding one is behind a button, and the form opens on a kind
 * the organisation can actually sync — never on a connected kind it has no connector for.
 */
export function KnowledgeSources({
  org,
  slug,
  sources,
  onChange,
  canEdit = true,
}: {
  org: string;
  slug: string;
  sources: KnowledgeSource[];
  onChange: () => void;
  /** `can.edit` of the base (S42-11): without it the sources are listed and nothing changes them. */
  canEdit?: boolean;
}) {
  const [adding, setAdding] = useState(false);
  // The person's choice of kind; until then, the first kind the organisation can sync.
  const [picked, setPicked] = useState<Kind | null>(null);
  // The procedure opens by itself once the person has chosen a kind, not when the page loads.
  const [chosen, setChosen] = useState(false);
  const [fields, setFields] = useState(EMPTY_FIELDS);
  const [refresh, setRefresh] = useState<RefreshDraft>(draftOf());
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<RefreshDraft>(draftOf());
  const [applyAll, setApplyAll] = useState(false);
  const [attachments, setAttachments] = useState(false);
  const [pageOnly, setPageOnly] = useState(false);
  const [documents, setDocuments] = useState(false);
  const [subPages, setSubPages] = useState(true);
  const [githubApp, setGithubApp] = useState(false);
  const [editApp, setEditApp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const guard = useEgressGuard();
  const { t } = useMessages();
  // A connected source picks one of the organisation's `documents/<kind>` connectors: never typed.
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
  });
  // Only an organisation administrator may set the flag; the API stays the judge (403/409 are shown as they come).
  const admin = isOrgAdmin(me.data ?? null, org);
  // What can serve a source: the `documents` connectors and the `mcp` ones, each asked of the server by kind.
  const documentConnectors = useQuery({
    queryKey: ["org-connectors", org, "documents"],
    queryFn: () => api.orgConnectors(org, { kind: "documents", limit: 200 }),
    select: (page) => page.items,
  });
  const mcpServers = useQuery({
    queryKey: ["org-connectors", org, "mcp"],
    queryFn: () => api.orgConnectors(org, { kind: "mcp", limit: 200 }),
    select: (page) => page.items,
  });
  const connectors = {
    data:
      documentConnectors.data && mcpServers.data
        ? [...documentConnectors.data, ...mcpServers.data]
        : undefined,
    isError: documentConnectors.isError || mcpServers.isError,
  };
  const kind: Kind = picked ?? firstUsableKind(connectors.data);
  const pickable = (connectors.data ?? []).filter((c) => servesSource(kind, c));
  const usable = (k: Kind) =>
    !CONNECTED.includes(k) ||
    !connectors.data ||
    connectors.data.some((c) => servesSource(k, c));
  const set =
    (key: keyof typeof fields) => (e: { target: { value: string } }) =>
      setFields({ ...fields, [key]: e.target.value });
  /** Runs a gesture; true when it went through. */
  async function act(gesture: () => Promise<unknown>): Promise<boolean> {
    setError(null);
    let done = true;
    try {
      await gesture();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.refused"),
      );
      done = false;
    }
    onChange();
    return done;
  }
  function close() {
    setAdding(false);
    setPicked(null);
    setChosen(false);
    setFields(EMPTY_FIELDS);
    setRefresh(draftOf());
    setAttachments(false);
    setPageOnly(false);
    setDocuments(false);
    setSubPages(true);
    setGithubApp(false);
  }
  return (
    <Card
      title={t("partsA.knowledgeSources.title")}
      action={
        canEdit ? (
          <div className="flex flex-wrap justify-end gap-2">
            {sources.length > 0 && (
              <button
                type="button"
                className={buttonClasses("secondary", "sm")}
                onClick={() => void act(() => api.syncKnowledgeBase(org, slug))}
              >
                {t("partsA.knowledgeSources.syncAll")}
              </button>
            )}
            {!adding && (
              <button
                type="button"
                className={buttonClasses("primary", "sm")}
                onClick={() => setAdding(true)}
              >
                <Plus aria-hidden className="size-3.5" strokeWidth={2} />
                {t("partsA.knowledgeSources.addSource")}
              </button>
            )}
          </div>
        ) : undefined
      }
    >
      <div className="space-y-3 text-sm">
        {sources.length === 0 ? (
          <p className="text-ink-muted">{t("partsA.knowledgeSources.none")}</p>
        ) : (
          <ul
            className="divide-y divide-line rounded-md border border-line"
            data-testid="knowledge-sources"
          >
            {sources.map((source) => {
              const state = sourceState(source);
              const Icon = KIND_ICON[source.kind as Kind] ?? Globe;
              return (
                <li
                  key={source.id}
                  className="space-y-2 px-3 py-3"
                  data-state={state.label}
                >
                  <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
                    <Icon
                      aria-hidden
                      className="mt-0.5 size-4 shrink-0 text-ink-muted"
                      strokeWidth={1.75}
                    />
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <strong>{source.name}</strong>
                        <Badge
                          tone={state.tone}
                          data-testid={`source-state-${source.id}`}
                        >
                          {state.label}
                        </Badge>
                      </p>
                      <p className="flex flex-wrap items-baseline gap-x-2 text-xs text-ink-muted">
                        <span>
                          {source.kind in KIND
                            ? t(KIND[source.kind as Kind])
                            : source.kind}
                        </span>
                        <span aria-hidden>·</span>
                        <SourceConnector org={org} source={source} />
                      </p>
                      <p className="text-xs">
                        {source.last_synced_at
                          ? t("partsA.knowledgeSources.synced", {
                              when: relative(source.last_synced_at),
                            })
                          : t("partsA.knowledgeSources.notSynced")}{" "}
                        · {syncSummary(source.last_summary)} ·{" "}
                        {t("partsA.knowledgeSources.documents", {
                          count: source.document_count ?? 0,
                        })}{" "}
                        · {refreshLabel(source)} · {nextSyncLabel(source)}
                      </p>
                    </div>
                    {canEdit && (
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          className={buttonClasses("secondary", "sm")}
                          onClick={() =>
                            void act(() =>
                              api.syncKnowledgeSource(org, slug, source.id),
                            )
                          }
                        >
                          {t("partsA.knowledgeSources.syncNow")}
                        </button>
                        <button
                          type="button"
                          className={buttonClasses("ghost", "sm")}
                          aria-expanded={editing === source.id}
                          onClick={() => {
                            setDraft(draftOf(source));
                            setApplyAll(false);
                            setEditApp(source.config?.github_app === true);
                            setEditing(
                              editing === source.id ? null : source.id,
                            );
                          }}
                        >
                          {t("partsA.knowledgeSources.editRefresh")}
                        </button>
                        <button
                          type="button"
                          className={buttonClasses("danger", "sm")}
                          aria-label={t("partsA.knowledgeSources.removeNamed", {
                            name: source.name,
                          })}
                          onClick={() =>
                            void act(() =>
                              api.deleteKnowledgeSource(org, slug, source.id),
                            )
                          }
                        >
                          {t("partsA.knowledgeSources.remove")}
                        </button>
                      </div>
                    )}
                  </div>
                  {source.last_error && (
                    <p
                      className="rounded border border-failed-line bg-failed-soft px-2 py-1 text-xs text-failed-ink"
                      data-testid={`source-error-${source.id}`}
                    >
                      {source.last_error}
                    </p>
                  )}
                  {truncationsOf(source.last_summary).length > 0 && (
                    <ul
                      className="text-xs text-waiting-ink"
                      data-testid={`source-truncations-${source.id}`}
                    >
                      {truncationsOf(source.last_summary).map((reason) => (
                        <li key={reason}>
                          {t("partsA.knowledge.cut", { reason })}
                        </li>
                      ))}
                    </ul>
                  )}
                  {editing === source.id && (
                    <form
                      className="grid w-full gap-2 rounded-md border border-line p-3 sm:grid-cols-3"
                      aria-label={t("partsA.knowledgeSources.editRefresh")}
                      onSubmit={(event) => {
                        event.preventDefault();
                        const targets = applyAll ? sources : [source];
                        const offered = githubAppOffered(
                          source.kind,
                          String(source.config?.url ?? ""),
                          admin,
                          source.connector,
                        );
                        const appChanged =
                          offered &&
                          editApp !== (source.config?.github_app === true);
                        void act(async () => {
                          for (const target of targets) {
                            // The flag is the edited source's own: never copied to the others.
                            const config =
                              appChanged && target.id === source.id
                                ? {
                                    config: {
                                      ...source.config,
                                      github_app: editApp,
                                    },
                                  }
                                : {};
                            await api.updateKnowledgeSource(
                              org,
                              slug,
                              target.id,
                              { ...refreshBody(draft), ...config },
                            );
                          }
                          setEditing(null);
                        });
                      }}
                    >
                      <RefreshFields value={draft} onChange={setDraft} />
                      {githubAppOffered(
                        source.kind,
                        String(source.config?.url ?? ""),
                        admin,
                        source.connector,
                      ) && (
                        <GithubAppField
                          checked={editApp}
                          onChange={setEditApp}
                        />
                      )}
                      <label className="flex items-center gap-1 text-xs">
                        <input
                          type="checkbox"
                          checked={applyAll}
                          onChange={(e) => setApplyAll(e.target.checked)}
                        />
                        {t("partsA.knowledgeSources.applyAll")}
                      </label>
                      <div className="flex gap-2">
                        <button
                          type="submit"
                          className={buttonClasses("primary", "sm")}
                        >
                          {t("partsA.knowledgeSources.saveRefresh")}
                        </button>
                        <button
                          type="button"
                          className={buttonClasses("ghost", "sm")}
                          onClick={() => setEditing(null)}
                        >
                          {t("partsA.common.cancel")}
                        </button>
                      </div>
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {canEdit && adding && (
          <form
            aria-label={t("partsA.knowledgeSources.addSource")}
            className="grid gap-2 rounded-md border border-line p-3 sm:grid-cols-3"
            onSubmit={(event) => {
              event.preventDefault();
              void act(() =>
                guard(
                  (allow) =>
                    api.createKnowledgeSource(org, slug, {
                      kind,
                      name: fields.name || t(KIND[kind]),
                      connector: CONNECTED.includes(kind)
                        ? fields.connector
                        : OPTIONALLY_CONNECTED.includes(kind)
                          ? fields.connector.trim() || null
                          : null,
                      config: sourceConfig(kind, {
                        ...fields,
                        attachments,
                        pageOnly,
                        documents,
                        descendants: subPages,
                        githubApp:
                          githubAppOffered(
                            kind,
                            fields.url,
                            admin,
                            fields.connector,
                          ) && githubApp,
                      }),
                      ...refreshBody(refresh),
                      ...egressFlag(allow),
                    }),
                  {
                    gesture: t("partsA.knowledgeSources.gesture", {
                      kind: t(KIND[kind]),
                      name: fields.name || t(KIND[kind]),
                    }),
                    origin: `knowledge-source:${fields.name || t(KIND[kind])}`,
                    reason: t("partsA.knowledgeSources.reason", {
                      kind: t(KIND[kind]),
                      name: fields.name || t(KIND[kind]),
                    }),
                  },
                ),
              ).then((done) => {
                if (done) close();
              });
            }}
          >
            <p className="text-sm font-medium sm:col-span-3">
              {t("partsA.knowledgeSources.addSource")}
            </p>
            <Labelled label={t("partsA.knowledgeSources.kindLabel")}>
              <Select
                aria-label={t("partsA.knowledgeSources.sourceKind")}
                value={kind}
                onChange={(e) => {
                  setPicked(e.target.value as Kind);
                  // A connector is of one kind: the one picked for another kind does not carry over.
                  setFields({ ...fields, connector: "" });
                  setChosen(true);
                }}
              >
                {(Object.keys(KIND_OPTION) as Kind[]).map((k) => (
                  <option key={k} value={k}>
                    {t(KIND_OPTION[k])}
                    {usable(k)
                      ? ""
                      : ` — ${t("partsA.knowledgeSources.noConnectorYet")}`}
                  </option>
                ))}
              </Select>
            </Labelled>
            <div
              className="flex flex-wrap items-end gap-2 sm:col-span-2"
              data-testid="source-procedures"
            >
              <ProcedurePanel target={sourceTarget(kind)} autoOpen={chosen} />
              {CONNECTED.includes(kind) && (
                <ProcedurePanel
                  target={
                    kind === "mcp"
                      ? connectorTarget("mcp", "mcp")
                      : connectorTarget("documents", kind)
                  }
                  label={t("partsA.knowledgeSources.setUpConnector")}
                  autoOpen={false}
                />
              )}
            </div>
            <Labelled label={t("partsA.knowledgeSources.name")}>
              <Input
                aria-label={t("partsA.knowledgeSources.sourceName")}
                placeholder={t(KIND[kind])}
                value={fields.name}
                onChange={set("name")}
              />
            </Labelled>
            {CONNECTED.includes(kind) && (
              <>
                {pickable.length > 0 || !connectors.data ? (
                  <Labelled label={t("partsA.knowledgeSources.connector")}>
                    <Select
                      aria-label={t("partsA.knowledgeSources.connectorOf", {
                        kind: connectorKindOf(kind),
                      })}
                      value={fields.connector}
                      onChange={set("connector")}
                    >
                      <option value="">
                        {t("partsA.knowledgeSources.connectorPick", {
                          kind: connectorKindOf(kind),
                        })}
                      </option>
                      {pickable.map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                        </option>
                      ))}
                    </Select>
                  </Labelled>
                ) : (
                  <p
                    className="rounded border border-waiting-line bg-waiting-soft px-2 py-1 text-xs text-waiting-ink sm:col-span-2"
                    data-testid="no-documents-connector"
                  >
                    {t("partsA.knowledgeSources.noKindConnector", {
                      what: CONNECTOR_NEEDED[kind]?.what ?? "",
                    })}{" "}
                    <Link
                      className="underline"
                      href={`/connectors/installed/new?type=${CONNECTOR_NEEDED[kind]?.type}`}
                    >
                      {t(
                        kind === "mcp"
                          ? "partsA.knowledgeSources.declareAn"
                          : "partsA.knowledgeSources.declareA",
                        { what: CONNECTOR_NEEDED[kind]?.what ?? "" },
                      )}
                    </Link>
                    .
                  </p>
                )}
              </>
            )}
            {kind === "sharepoint" ? (
              <>
                <Input
                  aria-label={t("partsA.knowledgeSources.site")}
                  placeholder={t("partsA.knowledgeSources.sitePlaceholder")}
                  value={fields.site}
                  onChange={set("site")}
                />
                <Input
                  aria-label={t("partsA.knowledgeSources.folder")}
                  placeholder={t("partsA.knowledgeSources.folderPlaceholder")}
                  value={fields.folder}
                  onChange={set("folder")}
                />
                <Input
                  aria-label={t("partsA.knowledgeSources.excludedPathsLabel")}
                  placeholder={t("partsA.knowledgeSources.excludedPlaceholder")}
                  value={fields.exclude}
                  onChange={set("exclude")}
                />
                <p className="text-xs text-ink-muted sm:col-span-3">
                  {withMarkup(t("partsA.knowledgeSources.sharepointHelp"), {
                    scope: <code>Sites.Selected</code>,
                  })}
                </p>
              </>
            ) : kind === "mcp" ? (
              <>
                <Labelled label={t("partsA.knowledgeSources.uriPrefix")}>
                  <Input
                    aria-label={t("partsA.knowledgeSources.uriPrefixLabel")}
                    placeholder="catalog://sales/"
                    value={fields.uriPrefix}
                    onChange={set("uriPrefix")}
                  />
                </Labelled>
                <Labelled label={t("partsA.knowledgeSources.mediaTypes")}>
                  <Input
                    aria-label={t("partsA.knowledgeSources.mediaTypesLabel")}
                    placeholder="text/markdown, application/pdf"
                    value={fields.mimeTypes}
                    onChange={set("mimeTypes")}
                  />
                </Labelled>
                <p className="text-xs text-ink-muted sm:col-span-3">
                  {t("partsA.knowledgeSources.mcpHelp")}
                </p>
              </>
            ) : kind === "confluence" ? (
              <>
                <Input
                  aria-label={t("partsA.knowledgeSources.spaceKey")}
                  placeholder={t("partsA.knowledgeSources.spaceKeyPlaceholder")}
                  value={fields.space}
                  onChange={set("space")}
                />
                <Input
                  aria-label={t("partsA.knowledgeSources.pageIds")}
                  placeholder={t("partsA.knowledgeSources.pageIdsPlaceholder")}
                  value={fields.pageId}
                  onChange={set("pageId")}
                />
                <label className="flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={subPages}
                    onChange={(e) => setSubPages(e.target.checked)}
                  />
                  {t("partsA.knowledgeSources.subPages")}
                </label>
                <label className="flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={attachments}
                    onChange={(e) => setAttachments(e.target.checked)}
                  />
                  {t("partsA.knowledgeSources.attachments")}
                </label>
                <p className="text-xs text-ink-muted sm:col-span-3">
                  {withMarkup(t("partsA.knowledgeSources.confluenceHelp"), {
                    path: <code>/pages/&lt;id&gt;/…</code>,
                  })}
                </p>
              </>
            ) : (
              <Labelled
                label={
                  kind === "web"
                    ? t("partsA.knowledgeSources.startAddress")
                    : t("partsA.knowledgeSources.repositoryAddress")
                }
                className="sm:col-span-2"
              >
                <Input
                  aria-label={t("partsA.knowledgeSources.url")}
                  placeholder="https://…"
                  value={fields.url}
                  onChange={set("url")}
                />
              </Labelled>
            )}
            {kind === "web" && (
              <>
                <label className="flex items-center gap-2 text-xs sm:col-span-3">
                  <input
                    type="checkbox"
                    checked={pageOnly}
                    onChange={(e) => setPageOnly(e.target.checked)}
                  />
                  {t("partsA.knowledgeSources.pageOnly")}
                </label>
                {!pageOnly && (
                  <>
                    <Labelled label={t("partsA.knowledgeSources.depth")}>
                      <Input
                        aria-label={t("partsA.knowledgeSources.depthLabel")}
                        type="number"
                        min={0}
                        max={5}
                        value={fields.depth}
                        onChange={set("depth")}
                      />
                    </Labelled>
                    <Labelled label={t("partsA.knowledgeSources.maxPages")}>
                      <Input
                        aria-label={t("partsA.knowledgeSources.maxPagesLabel")}
                        type="number"
                        min={1}
                        max={500}
                        value={fields.maxPages}
                        onChange={set("maxPages")}
                      />
                    </Labelled>
                  </>
                )}
                <label className="flex items-center gap-2 text-xs sm:col-span-3">
                  <input
                    type="checkbox"
                    checked={documents}
                    onChange={(e) => setDocuments(e.target.checked)}
                  />
                  {t("partsA.knowledgeSources.linkedDocuments")}
                </label>
                <Labelled
                  label={t("partsA.knowledgeSources.excludedPaths")}
                  className="sm:col-span-2"
                >
                  <Input
                    aria-label={t("partsA.knowledgeSources.excludedPathsLabel")}
                    placeholder="/es/*, /pt/*"
                    value={fields.exclude}
                    onChange={set("exclude")}
                  />
                </Labelled>
                <Disclosure
                  className="sm:col-span-3"
                  title={t("partsA.knowledgeSources.advanced")}
                  summary={
                    fields.connector
                      ? t("partsA.knowledgeSources.signedInThrough", {
                          connector: fields.connector,
                        })
                      : t("partsA.knowledgeSources.anonymous")
                  }
                >
                  <WebAccess
                    connectors={pickable}
                    loaded={Boolean(connectors.data)}
                    connector={fields.connector}
                    onConnector={set("connector")}
                    headers={fields.headers}
                    onHeaders={set("headers")}
                  />
                </Disclosure>
              </>
            )}
            {kind === "git" && (
              <>
                <Input
                  aria-label={t("partsA.knowledgeSources.ref")}
                  placeholder={t("partsA.knowledgeSources.refPlaceholder")}
                  value={fields.ref}
                  onChange={set("ref")}
                />
                <Input
                  aria-label={t("partsA.knowledgeSources.paths")}
                  placeholder="docs/*.md, *.md"
                  value={fields.paths}
                  onChange={set("paths")}
                />
                <Select
                  aria-label={t("partsA.knowledgeSources.gitConnector")}
                  value={fields.connector}
                  onChange={set("connector")}
                  className="sm:col-span-2"
                >
                  <option value="">
                    {t("partsA.knowledgeSources.publicNoConnector")}
                  </option>
                  {pickable.map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.name}
                    </option>
                  ))}
                </Select>
                {githubAppOffered(
                  kind,
                  fields.url,
                  admin,
                  fields.connector,
                ) && (
                  <GithubAppField checked={githubApp} onChange={setGithubApp} />
                )}
              </>
            )}
            <RefreshFields value={refresh} onChange={setRefresh} />
            <div className="flex flex-wrap gap-2 sm:col-span-3">
              <button
                type="submit"
                className={buttonClasses("primary", "sm")}
                disabled={!usable(kind)}
                title={
                  usable(kind)
                    ? undefined
                    : t("partsA.knowledgeSources.declareFirst")
                }
              >
                {t("partsA.knowledgeSources.add")}
              </button>
              <button
                type="button"
                className={buttonClasses("ghost", "sm")}
                onClick={close}
              >
                {t("partsA.common.cancel")}
              </button>
            </div>
          </form>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

/** The GitHub App checkbox of a git source, with what it does. */
function GithubAppField({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="space-y-1 sm:col-span-3" data-testid="github-app-field">
      <label className="flex items-center gap-2 text-xs">
        <input
          type="checkbox"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />
        {githubAppLabel()}
      </label>
      <p className="text-xs text-ink-muted">{githubAppHelp()}</p>
    </div>
  );
}

/**
 * How a web source reaches a site behind a login (S47-48): through a `documents/web` connector, which
 * holds the credential as a secret and is pinned to the site's host, plus plain headers of the source's
 * own (`Accept-Language`). A header that looks like a credential is flagged here and refused by the API:
 * it would be stored in the clear.
 */
function WebAccess({
  connectors,
  loaded,
  connector,
  onConnector,
  headers,
  onHeaders,
}: {
  connectors: { name: string }[];
  loaded: boolean;
  connector: string;
  onConnector: (e: { target: { value: string } }) => void;
  headers: string;
  onHeaders: (e: { target: { value: string } }) => void;
}) {
  const secretLike = Object.keys(headersOf(headers)).filter((name) =>
    CREDENTIAL_HEADER.test(name),
  );
  const { t } = useMessages();
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-end gap-2">
        <Labelled
          label={t("partsA.knowledgeSources.authentication")}
          className="min-w-[16rem]"
        >
          <Select
            aria-label={t("partsA.knowledgeSources.webConnector")}
            value={connector}
            onChange={onConnector}
          >
            <option value="">
              {t("partsA.knowledgeSources.anonymousPublic")}
            </option>
            {connectors.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </Select>
        </Labelled>
        <ProcedurePanel
          target={connectorTarget("documents", "web")}
          label={t("partsA.knowledgeSources.setUpLogin")}
          autoOpen={false}
        />
      </div>
      <p className="text-xs text-ink-muted">
        {withMarkup(t("partsA.knowledgeSources.loginHelp"), {
          bearer: <strong>{t("partsA.knowledgeSources.bearerToken")}</strong>,
          basic: <strong>HTTP Basic</strong>,
          header: <strong>{t("partsA.knowledgeSources.namedHeader")}</strong>,
          type: <code>documents/web</code>,
        })}
        {loaded && connectors.length === 0 && (
          <>
            {" "}
            <Link
              className="underline"
              href="/connectors/installed/new?type=documents/web"
              data-testid="no-web-connector"
            >
              {t("partsA.knowledgeSources.declareLogin")}
            </Link>
          </>
        )}
      </p>
      <Labelled label={t("partsA.knowledgeSources.headers")}>
        <Textarea
          aria-label={t("partsA.knowledgeSources.headersLabel")}
          className="min-h-16 font-mono text-xs"
          placeholder={"Accept-Language: fr\nX-Requested-With: tranibor"}
          value={headers}
          onChange={onHeaders}
        />
      </Labelled>
      {secretLike.length > 0 && (
        <p className="text-xs text-danger-text" data-testid="secret-header">
          {t("partsA.knowledgeSources.secretHeader", {
            names: secretLike.join(", "),
          })}
        </p>
      )}
    </div>
  );
}
