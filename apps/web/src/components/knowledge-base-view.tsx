// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRecordVisit } from "@/lib/use-recents";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { KnowledgeAccess } from "@/components/knowledge-access";
import { KnowledgeDataClass } from "@/components/knowledge-data-class";
import { KnowledgeDistill } from "@/components/knowledge-distill";
import { KnowledgeConflictsCard } from "@/components/knowledge-conflicts";
import { KnowledgeExternal } from "@/components/knowledge-external";
import { KnowledgeHealthCard } from "@/components/knowledge-health";
import {
  KnowledgeServing,
  KnowledgeStatusBanner,
  KnowledgeUsedBy,
} from "@/components/knowledge-overview";
import { KnowledgeSources } from "@/components/knowledge-sources";
import {
  Badge,
  Card,
  Dot,
  Empty,
  ErrorNote,
  Heading,
  Input,
  buttonClasses,
  type Tone,
} from "@/components/ui";
import { Download, FileText, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  distillationLabel,
  documentStatus,
  isExternal,
  okfBadge,
  permissionsOf,
  stillConverting,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import { skillHref } from "@/lib/skill-slug";

/** What the page shows while the index panel's code loads. */
function LoadingIndex() {
  const { t } = useMessages();
  return (
    <p className="text-sm text-ink-muted">
      {t("partsA.knowledgeBase.loadingIndex")}
    </p>
  );
}

// Only an `index` base shows the search and eval panel: loaded when needed, outside the page's chunk.
const KnowledgeIndex = dynamic(
  () => import("@/components/knowledge-index").then((m) => m.KnowledgeIndex),
  {
    ssr: false,
    loading: () => <LoadingIndex />,
  },
);

type Filter = "all" | "ready" | "working" | "failed";
/** The documents list's filters: pending and converting are one group, work still running. */
const FILTERS: { key: Filter; label: MessageKey; tone?: Tone }[] = [
  { key: "all", label: "partsA.knowledgeBase.filter.all" },
  { key: "ready", label: "partsA.knowledgeBase.filter.ready", tone: "ok" },
  {
    key: "working",
    label: "partsA.knowledgeBase.filter.working",
    tone: "running",
  },
  {
    key: "failed",
    label: "partsA.knowledgeBase.filter.failed",
    tone: "danger",
  },
];
/** What each filter asks the server for (ADR 0206): the documents are filtered and paged there, never here. */
const STATES: Record<Filter, string[] | undefined> = {
  all: undefined,
  ready: ["ready"],
  working: ["pending", "converting"],
  failed: ["failed", "index_failed"],
};
/** A page of the documents table: the server answers the next one by its cursor ("More"). */
export const DOCUMENTS_PAGE = 50;
/** How long the search waits after the last keystroke before it asks the server. */
const SEARCH_PAUSE_MS = 300;
const countOf = (counts: Record<string, number>, key: Filter): number =>
  key === "working"
    ? (counts.pending ?? 0) + (counts.converting ?? 0)
    : key === "failed"
      ? // A document the index refused (#3370) is a failure the reader must see, not a ready one.
        (counts.failed ?? 0) + (counts.index_failed ?? 0)
      : (counts[key] ?? 0);

/**
 * One knowledge base: first whether it can be used now (a status banner), which agents read it and
 * who reads it, how runs are served it; then its documents with where each conversion stands
 * (upload, retry, read), its sources, its index, and who holds a role on it. Shown
 * by the organisation's registry (`/knowledge/<kb>`) and inside a project (`/p/<p>/knowledge/<kb>`,
 * S39-14): `back` says where the crumb leads, `headingLevel` keeps one h1 per page (a project's
 * layout already prints the project name as the h1).
 */
export function KnowledgeBaseView({
  slug,
  back,
  headingLevel = "h1",
}: {
  slug: string;
  back: { href: string; label: string };
  headingLevel?: "h1" | "h2";
}) {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const base = useQuery({
    queryKey: ["knowledge-base", org, slug],
    queryFn: () => api.knowledgeBase(org, slug),
    // A conversion runs in the background: the page follows it until nothing is pending.
    refetchInterval: (query) =>
      stillConverting(query.state.data) ||
      query.state.data?.distillation?.status === "running"
        ? 2000
        : false,
  });
  useRecordVisit("knowledge", `/knowledge/${slug}`, base.data?.name);
  const [shown, setShown] = useState<string | null>(null);
  const document = useQuery({
    queryKey: ["knowledge-document", org, slug, shown],
    queryFn: () => api.knowledgeDocument(org, slug, shown ?? ""),
    enabled: shown !== null,
  });
  const file = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const wait = setTimeout(() => setSearch(text.trim()), SEARCH_PAUSE_MS);
    return () => clearTimeout(wait);
  }, [text]);
  // The server's counts, over the whole base: the filters and the total do not depend on the pages read.
  const counts: Record<string, number> = base.data?.documents_by_status ?? {};
  // A filter whose last document left (converted, deleted) falls back to all of them.
  const active: Filter =
    filter !== "all" && countOf(counts, filter) === 0 ? "all" : filter;
  const converting = stillConverting(base.data);
  const pages = useInfiniteQuery({
    queryKey: ["knowledge-documents", org, slug, search, active],
    queryFn: ({ pageParam }) =>
      api.knowledgeDocuments(org, slug, {
        q: search || undefined,
        status: STATES[active],
        cursor: pageParam,
        limit: DOCUMENTS_PAGE,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
    // An external base holds no document: nothing to list, and the API would refuse it.
    enabled: base.data !== undefined && !isExternal(base.data),
    // The rows follow a conversion like the base does: their status changes under the reader's eyes.
    refetchInterval: converting ? 2000 : false,
  });
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["knowledge-base", org, slug] }),
      client.invalidateQueries({
        queryKey: ["knowledge-documents", org, slug],
      }),
    ]);
  async function upload(files: FileList) {
    setError(null);
    setNotice(null);
    for (const one of Array.from(files)) {
      try {
        const sent = await api.uploadKnowledgeDocument(org, slug, one);
        setNotice(
          t("partsA.knowledgeBase.uploaded", {
            filename: sent.filename,
            status: sent.status,
          }),
        );
      } catch (cause) {
        setError(
          t("partsA.knowledgeBase.uploadFailed", {
            name: one.name,
            reason:
              cause instanceof Error
                ? cause.message
                : t("partsA.common.Refused"),
          }),
        );
      }
    }
    if (file.current) file.current.value = "";
    await refresh();
  }
  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    }
    await refresh();
  }
  /** The base as an Open Knowledge Format bundle (ADR 0174): the browser saves `<slug>.okf.zip`. */
  async function download() {
    setError(null);
    try {
      const bundle = await api.exportKnowledgeBase(org, slug);
      const link = window.document.createElement("a");
      link.href = URL.createObjectURL(bundle);
      link.download = `${slug}.okf.zip`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    }
  }
  if (base.error) return <ErrorNote>{String(base.error)}</ErrorNote>;
  if (!base.data) return <Empty>{t("partsA.knowledgeBase.reading")}</Empty>;
  const total = base.data.document_count ?? 0;
  const listed = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const can = permissionsOf(base.data);
  const external = isExternal(base.data);
  // The server's sentence for what this person may not do: shown where the gesture would be.
  const why = base.data.cannot_reason ?? undefined;
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="flex flex-wrap items-baseline gap-3">
          <Link
            href={back.href}
            className="text-sm text-ink-muted hover:underline"
          >
            {back.label}
          </Link>
          <span aria-hidden className="text-ink-muted">
            /
          </span>
          <Heading as={headingLevel} size="lg">
            {base.data.name}
          </Heading>
          <span className="font-mono text-xs text-ink-muted">
            {base.data.slug}
          </span>
        </div>
        {base.data.description && (
          <p className="max-w-3xl text-sm text-ink-muted">
            {base.data.description}
          </p>
        )}
      </div>
      <KnowledgeStatusBanner base={base.data} />
      {external ? (
        <>
          <KnowledgeUsedBy base={base.data} />
          <KnowledgeExternal
            org={org}
            base={base.data}
            canEdit={can.widen}
            onChange={() => void refresh()}
          />
        </>
      ) : (
        <>
          <div className="grid gap-6 lg:grid-cols-2">
            <KnowledgeUsedBy base={base.data} />
            <KnowledgeServing
              base={base.data}
              canEdit={can.edit}
              why={why}
              onChange={(mode) =>
                void act(() =>
                  api.updateKnowledgeBase(org, slug, { serving_mode: mode }),
                )
              }
            >
              <div
                className="space-y-1 border-t border-line pt-3"
                data-testid="knowledge-distillation"
              >
                <p className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-ink-muted">
                    {t("partsA.knowledgeBase.principlesSkill")}
                  </span>
                  <span>{distillationLabel(base.data.distillation)}</span>
                  {base.data.distillation?.skill ? (
                    <Link
                      href={skillHref(String(base.data.distillation.skill))}
                      className="underline"
                    >
                      {t("partsA.knowledgeBase.review")}
                    </Link>
                  ) : null}
                </p>
                <p className="text-xs text-ink-muted">
                  {t("partsA.knowledgeBase.principlesHelp")}
                </p>
                {/* The run and the estimate are cards: each takes a line of its own under the buttons. */}
                <div className="flex flex-wrap items-center gap-2 [&>div]:basis-full [&>section]:basis-full">
                  {can.distill ? (
                    <KnowledgeDistill
                      org={org}
                      slug={slug}
                      onStarted={refresh}
                      distillation={base.data.distillation}
                    />
                  ) : (
                    <>
                      <button
                        type="button"
                        className={buttonClasses("secondary", "sm")}
                        disabled
                        title={why}
                      >
                        {t("partsA.knowledge.distill")}
                      </button>
                      {why && (
                        <span className="text-xs text-ink-muted">{why}</span>
                      )}
                    </>
                  )}
                </div>
              </div>
            </KnowledgeServing>
          </div>
          <KnowledgeHealthCard
            org={org}
            slug={slug}
            base={base.data}
            canEdit={can.edit}
            why={why}
            onIndexed={(indexed) =>
              void act(() => api.updateKnowledgeBase(org, slug, { indexed }))
            }
          />
          <KnowledgeConflictsCard
            org={org}
            slug={slug}
            base={base.data}
            canEdit={can.edit}
            onChanged={() => void refresh()}
          />
          <Card
            title={t("partsA.knowledgeBase.documents")}
            icon={FileText}
            action={
              <div className="flex flex-wrap items-center gap-2">
                {total > 0 && (
                  <button
                    type="button"
                    className={buttonClasses("secondary", "sm")}
                    title={t("partsA.knowledgeBase.downloadTitle")}
                    onClick={() => void download()}
                  >
                    <Download
                      aria-hidden
                      className="size-3.5"
                      strokeWidth={2}
                    />
                    {t("partsA.knowledgeBase.download")}
                  </button>
                )}
                {can.edit && (
                  <label
                    className={cn(
                      buttonClasses("primary", "sm"),
                      "cursor-pointer focus-within:outline-2 focus-within:outline-primary",
                    )}
                  >
                    <Upload aria-hidden className="size-3.5" strokeWidth={2} />
                    {t("partsA.knowledgeBase.upload")}
                    <input
                      ref={file}
                      type="file"
                      multiple
                      aria-label={t("partsA.knowledgeBase.toUpload")}
                      className="sr-only"
                      accept=".docx,.pptx,.xlsx,.pdf,.md,.markdown,.html,.htm,.txt,.yaml,.yml,.json,.toml"
                      onChange={(event) => {
                        if (event.target.files?.length)
                          void upload(event.target.files);
                      }}
                    />
                  </label>
                )}
              </div>
            }
          >
            <div className="space-y-3">
              {can.edit ? (
                <p className="text-xs text-ink-muted">
                  {t("partsA.knowledgeBase.formats")}
                </p>
              ) : (
                <p
                  className="text-sm text-ink-muted"
                  data-testid="knowledge-read-only"
                >
                  {why ?? t("partsA.knowledgeBase.readOnly")}
                </p>
              )}
              {notice && (
                <p role="status" className="text-sm">
                  {notice}
                </p>
              )}
              {error && <ErrorNote>{error}</ErrorNote>}
              {total === 0 ? (
                <Empty title={t("partsA.knowledgeBase.noDocument")}>
                  {can.edit
                    ? t("partsA.knowledgeBase.uploadOrAdd")
                    : t("partsA.knowledgeBase.nobodyAdded")}
                </Empty>
              ) : (
                <>
                  <Input
                    type="search"
                    aria-label={t("partsA.knowledgeBase.searchByName")}
                    placeholder={t("partsA.knowledgeBase.searchPlaceholder")}
                    value={text}
                    onChange={(event) => setText(event.target.value)}
                    className="max-w-sm"
                  />
                  <div
                    className="flex flex-wrap gap-2"
                    role="group"
                    aria-label={t("partsA.knowledgeBase.filterByStatus")}
                    data-testid="knowledge-document-filter"
                  >
                    {FILTERS.filter(
                      (f) => f.key === "all" || countOf(counts, f.key) > 0,
                    ).map((f) => (
                      <button
                        key={f.key}
                        type="button"
                        aria-pressed={active === f.key}
                        onClick={() => setFilter(f.key)}
                        className={cn(
                          "inline-flex items-center gap-1.5 rounded-pill border px-2.5 py-0.5 text-xs font-medium",
                          active === f.key
                            ? "border-line-strong bg-surface-muted text-ink"
                            : "border-line text-ink-muted hover:text-ink",
                        )}
                      >
                        {f.tone && <Dot tone={f.tone} />}
                        {t(f.label)}
                        <span className="font-mono tabular-nums">
                          {f.key === "all" ? total : countOf(counts, f.key)}
                        </span>
                      </button>
                    ))}
                  </div>
                  {pages.error ? (
                    <ErrorNote>{String(pages.error)}</ErrorNote>
                  ) : !pages.data ? (
                    <p className="text-sm text-ink-muted">
                      {t("partsA.knowledgeBase.readingDocuments")}
                    </p>
                  ) : listed.length === 0 ? (
                    <Empty>
                      {search
                        ? t("partsA.knowledgeBase.noMatch", { search })
                        : t("partsA.knowledgeBase.noneInState")}
                    </Empty>
                  ) : (
                    <div className="overflow-x-auto">
                      <table
                        className="w-full text-sm"
                        data-testid="knowledge-documents"
                      >
                        <thead className="text-left text-xs text-ink-muted">
                          <tr>
                            <th className="py-1 font-normal">
                              {t("partsA.knowledgeBase.document")}
                            </th>
                            <th className="py-1 font-normal">
                              {t("partsA.knowledgeBase.status")}
                            </th>
                            <th className="py-1 font-normal">
                              {t("partsA.knowledgeBase.uploadedAt")}
                            </th>
                            <th className="py-1 font-normal" />
                          </tr>
                        </thead>
                        <tbody>
                          {listed.map((doc) => {
                            const status = documentStatus(doc.status) ?? {
                              label: doc.status,
                              tone: "neutral" as const,
                            };
                            const lifecycle = okfBadge(doc);
                            return (
                              <tr
                                key={doc.id}
                                className="border-t border-line align-top"
                                data-status={doc.status}
                              >
                                <td className="py-2 pr-3">
                                  <button
                                    type="button"
                                    className="text-left font-medium hover:underline"
                                    onClick={() => setShown(doc.id)}
                                  >
                                    {doc.title}
                                  </button>
                                  <p className="font-mono text-xs text-ink-muted">
                                    {doc.filename} ·{" "}
                                    {Math.max(
                                      1,
                                      Math.round(doc.size_bytes / 1024),
                                    )}{" "}
                                    KiB
                                    {doc.source_url && (
                                      <>
                                        {" · "}
                                        <a
                                          href={doc.source_url}
                                          className="underline"
                                          target="_blank"
                                          rel="noreferrer"
                                        >
                                          {t("partsA.knowledgeBase.atSource")}
                                        </a>
                                      </>
                                    )}
                                  </p>
                                  {doc.error && (
                                    <p className="mt-1 text-xs text-failed-ink">
                                      {doc.error}
                                    </p>
                                  )}
                                  {(doc.warnings ?? []).length > 0 && (
                                    <ul
                                      className="mt-1 text-xs text-waiting-ink"
                                      data-testid={`document-warnings-${doc.id}`}
                                    >
                                      {(doc.warnings ?? []).map((warning) => (
                                        <li key={warning}>
                                          {t("partsA.knowledge.cut", {
                                            reason: warning,
                                          })}
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                </td>
                                <td className="py-2 pr-3">
                                  <Badge tone={status.tone}>
                                    {status.label}
                                  </Badge>
                                  {lifecycle && (
                                    <span
                                      className="ml-1"
                                      title={lifecycle.title}
                                      data-testid={`document-okf-${doc.id}`}
                                    >
                                      <Badge tone={lifecycle.tone}>
                                        {lifecycle.label}
                                      </Badge>
                                    </span>
                                  )}
                                </td>
                                <td className="py-2 pr-3 text-xs text-ink-muted">
                                  {doc.created_at
                                    ? relative(doc.created_at)
                                    : "—"}
                                </td>
                                <td className="py-2">
                                  <div className="flex justify-end gap-2">
                                    {doc.status === "failed" && can.edit && (
                                      <button
                                        type="button"
                                        className={buttonClasses(
                                          "secondary",
                                          "sm",
                                        )}
                                        onClick={() =>
                                          void act(() =>
                                            api.convertKnowledgeDocument(
                                              org,
                                              slug,
                                              doc.id,
                                            ),
                                          )
                                        }
                                      >
                                        {t("partsA.knowledgeBase.convertAgain")}
                                      </button>
                                    )}
                                    {can.edit ? (
                                      <button
                                        type="button"
                                        className={buttonClasses(
                                          "danger",
                                          "sm",
                                        )}
                                        onClick={() =>
                                          void act(() =>
                                            api.deleteKnowledgeDocument(
                                              org,
                                              slug,
                                              doc.id,
                                            ),
                                          )
                                        }
                                      >
                                        {t("partsA.knowledgeBase.delete")}
                                      </button>
                                    ) : (
                                      <button
                                        type="button"
                                        className={buttonClasses(
                                          "danger",
                                          "sm",
                                        )}
                                        disabled
                                        title={why}
                                      >
                                        {t("partsA.knowledgeBase.delete")}
                                      </button>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {pages.data && listed.length > 0 && (
                    <div
                      className="flex flex-wrap items-center gap-3 text-xs text-ink-muted"
                      data-testid="knowledge-documents-shown"
                    >
                      <span>
                        {t("partsA.knowledgeBase.shown", {
                          count: listed.length,
                        })}
                        {!search && (
                          <>
                            {" "}
                            {t("partsA.knowledgeBase.ofTotal", {
                              total:
                                active === "all"
                                  ? total
                                  : countOf(counts, active),
                            })}
                          </>
                        )}
                      </span>
                      {pages.hasNextPage && (
                        <button
                          type="button"
                          className={buttonClasses("secondary", "sm")}
                          disabled={pages.isFetchingNextPage}
                          onClick={() => void pages.fetchNextPage()}
                        >
                          {t("partsA.knowledgeBase.more")}
                        </button>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </Card>
          <KnowledgeSources
            org={org}
            slug={slug}
            sources={base.data.sources ?? []}
            onChange={() => void refresh()}
            canEdit={can.edit}
          />
          {base.data.serving_mode === "index" && (
            <KnowledgeIndex
              org={org}
              base={base.data}
              onChange={() => void refresh()}
              canEdit={can.edit}
            />
          )}
        </>
      )}
      <KnowledgeAccess
        org={org}
        base={base.data}
        onChange={() => void refresh()}
      />
      <KnowledgeDataClass
        org={org}
        base={base.data}
        onChange={() => void refresh()}
      />
      {shown && (
        <Card
          title={document.data?.title ?? t("partsA.knowledgeBase.document")}
          action={
            <button
              type="button"
              className={buttonClasses("ghost", "sm")}
              onClick={() => setShown(null)}
            >
              {t("partsA.knowledgeBase.close")}
            </button>
          }
        >
          {document.error ? (
            <ErrorNote>{String(document.error)}</ErrorNote>
          ) : !document.data ? (
            <p className="text-sm text-ink-muted">
              {t("partsA.knowledgeBase.readingDocument")}
            </p>
          ) : document.data.markdown ? (
            <>
              {(document.data.warnings ?? []).map((warning) => (
                <p
                  key={warning}
                  className="mb-2 text-xs text-warn"
                  data-testid="knowledge-document-warning"
                >
                  {t("partsA.knowledge.cut", { reason: warning })}
                </p>
              ))}
              <pre
                className="max-h-[32rem] overflow-auto whitespace-pre-wrap font-mono text-xs"
                data-testid="knowledge-markdown"
              >
                {document.data.markdown}
              </pre>
            </>
          ) : (
            <p className="text-sm text-ink-muted">
              {t("partsA.knowledgeBase.notConverted", {
                status: document.data.status,
              })}
            </p>
          )}
        </Card>
      )}
    </div>
  );
}
