// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Badge,
  Card,
  Dot,
  Drawer,
  Empty,
  ErrorNote,
  Input,
  buttonClasses,
  type Tone,
} from "@/components/ui";
import { Download, FileText, Upload } from "lucide-react";
import { KnowledgeDocumentOcrLine } from "@/components/knowledge-ocr";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  documentStatus,
  okfBadge,
  permissionsOf,
  stillConverting,
} from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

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

/** Keeps the address in step with what is shown (S88-23), so that it can be sent to someone. */
function toAddress(name: "status" | "document", value: string | null) {
  const url = new URL(window.location.href);
  if (value === null) url.searchParams.delete(name);
  else url.searchParams.set(name, value);
  window.history.replaceState(null, "", url);
}

/**
 * A built-in base's documents, the Documents tab of its page: where each conversion stands (upload, retry,
 * delete), found by name and filtered by status on the server a page at a time (ADR 0206), the base
 * downloaded as an OKF bundle (ADR 0174). A document opens in a drawer beside the list, so reading one
 * never sends the reader to the bottom of the page. The address says both (S88-23): `?status=failed` filters
 * the list, `?document=<id>` opens one, and a document that could not be read says why there.
 */
export function KnowledgeDocuments({
  org,
  slug,
  base,
  onChange,
}: {
  org: string;
  slug: string;
  base: KnowledgeBase;
  onChange: () => Promise<unknown>;
}) {
  const { t } = useMessages();
  const asked = useSearchParams();
  const askedDocument = asked?.get("document") ?? null;
  const askedFilter: Filter =
    FILTERS.find((f) => f.key === asked?.get("status"))?.key ?? "all";
  const [shown, setShown] = useState(askedDocument);
  const [filter, setFilter] = useState<Filter>(askedFilter);
  // A link followed while this tab is open, or the browser's Back, changes the address under the list.
  const [followed, setFollowed] = useState({ askedDocument, askedFilter });
  if (
    followed.askedDocument !== askedDocument ||
    followed.askedFilter !== askedFilter
  ) {
    setFollowed({ askedDocument, askedFilter });
    setShown(askedDocument);
    setFilter(askedFilter);
  }
  function open(id: string | null) {
    setShown(id);
    toAddress("document", id);
  }
  function choose(next: Filter) {
    setFilter(next);
    toAddress("status", next === "all" ? null : next);
  }
  const document = useQuery({
    queryKey: ["knowledge-document", org, slug, shown],
    queryFn: () => api.knowledgeDocument(org, slug, shown ?? ""),
    enabled: shown !== null,
  });
  const file = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const wait = setTimeout(() => setSearch(text.trim()), SEARCH_PAUSE_MS);
    return () => clearTimeout(wait);
  }, [text]);
  // The server's counts, over the whole base: the filters and the total do not depend on the pages read.
  const counts: Record<string, number> = base.documents_by_status ?? {};
  // A filter whose last document left (converted, deleted) falls back to all of them.
  const active: Filter =
    filter !== "all" && countOf(counts, filter) === 0 ? "all" : filter;
  const converting = stillConverting(base);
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
    // The rows follow a conversion like the base does: their status changes under the reader's eyes.
    refetchInterval: converting ? 2000 : false,
  });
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
    await onChange();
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
    await onChange();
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
  const total = base.document_count ?? 0;
  const listed = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const can = permissionsOf(base);
  // The server's sentence for what this person may not do: shown where the gesture would be.
  const why = base.cannot_reason ?? undefined;
  return (
    <>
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
                <Download aria-hidden className="size-3.5" strokeWidth={2} />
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
                    onClick={() => choose(f.key)}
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
                                onClick={() => open(doc.id)}
                              >
                                {doc.title}
                              </button>
                              <p className="font-mono text-xs text-ink-muted">
                                {doc.filename} ·{" "}
                                {Math.max(1, Math.round(doc.size_bytes / 1024))}{" "}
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
                                  {doc.needs_new_file
                                    ? t("partsA.knowledgeHealth.needsNewFile")
                                    : doc.error}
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
                              <Badge tone={status.tone}>{status.label}</Badge>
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
                              {doc.created_at ? relative(doc.created_at) : "—"}
                            </td>
                            <td className="py-2">
                              <div className="flex justify-end gap-2">
                                {doc.status === "failed" && can.edit && !doc.needs_new_file && (
                                  <button
                                    type="button"
                                    className={buttonClasses("secondary", "sm")}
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
                                    className={buttonClasses("danger", "sm")}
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
                                    className={buttonClasses("danger", "sm")}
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
                            active === "all" ? total : countOf(counts, active),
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
      <Drawer
        open={shown !== null}
        onClose={() => open(null)}
        title={document.data?.title ?? t("partsA.knowledgeBase.document")}
      >
        <div data-testid="knowledge-document-viewer">
          {document.data && (
            <KnowledgeDocumentOcrLine
              org={org}
              slug={slug}
              document={document.data}
              canEdit={can.edit}
              onChange={() => {
                void document.refetch();
                void onChange();
              }}
            />
          )}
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
            <div
              className="space-y-2 text-sm"
              data-testid="knowledge-document-unread"
            >
              <p className="text-ink-muted">
                {t("partsA.knowledgeBase.notConverted", {
                  status:
                    documentStatus(document.data.status)?.label ??
                    document.data.status,
                })}
              </p>
              {document.data.error && (
                <p className="text-failed-ink">
                  {document.data.needs_new_file
                    ? t("partsA.knowledgeHealth.needsNewFile")
                    : document.data.error}
                </p>
              )}
              {document.data.source_url && (
                <a
                  href={document.data.source_url}
                  className="underline"
                  target="_blank"
                  rel="noreferrer"
                >
                  {t("partsA.knowledgeBase.atSource")}
                </a>
              )}
            </div>
          )}
        </div>
      </Drawer>
    </>
  );
}
