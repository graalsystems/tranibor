// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRecordVisit } from "@/lib/use-recents";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";
import { KnowledgeAccess } from "@/components/knowledge-access";
import { KnowledgeDataClass } from "@/components/knowledge-data-class";
import { KnowledgeOcr } from "@/components/knowledge-ocr";
import { KnowledgeDistill } from "@/components/knowledge-distill";
import { KnowledgeConflictsCard } from "@/components/knowledge-conflicts";
import { KnowledgeDocuments } from "@/components/knowledge-documents";
import { KnowledgeExternal } from "@/components/knowledge-external";
import {
  KnowledgeHealthCard,
  type KnowledgeLinks,
} from "@/components/knowledge-health";
import {
  KnowledgeIndicators,
  KnowledgeServing,
  KnowledgeStatusBanner,
  KnowledgeUsedBy,
} from "@/components/knowledge-overview";
import { KnowledgeProperties } from "@/components/knowledge-properties";
import { KnowledgeSources } from "@/components/knowledge-sources";
import {
  Empty,
  ErrorNote,
  Heading,
  Tabs,
  buttonClasses,
  tabClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  distillationLabel,
  isExternal,
  permissionsOf,
  stillConverting,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import { skillHref } from "@/lib/skill-slug";
import type { KnowledgeBase } from "@/lib/types";

export { DOCUMENTS_PAGE } from "@/components/knowledge-documents";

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

/** The sections of a base's page, each a tab whose name is in the address (`?tab=`). */
export type KnowledgeTab =
  "overview" | "documents" | "sources" | "quality" | "index" | "access";

const TAB_LABELS: Record<KnowledgeTab, MessageKey> = {
  overview: "partsA.knowledgeBase.tab.overview",
  documents: "partsA.knowledgeBase.tab.documents",
  sources: "partsA.knowledgeBase.tab.sources",
  quality: "partsA.knowledgeBase.tab.quality",
  index: "partsA.knowledgeBase.tab.index",
  access: "partsA.knowledgeBase.tab.access",
};

/**
 * The tabs a base offers: an external base holds no document, source or index of its own (ADR 0291), and
 * only an `index` base has a ranking, a search and an eval set to show.
 */
export function tabsOf(base: KnowledgeBase): KnowledgeTab[] {
  if (isExternal(base)) return ["overview", "access"];
  return [
    "overview",
    "documents",
    "sources",
    "quality",
    ...(base.serving_mode === "index" ? (["index"] as const) : []),
    "access",
  ];
}

/** What a tab counts, beside its name: the documents and the sources, so the reader knows before opening. */
function countOf(base: KnowledgeBase, tab: KnowledgeTab): number | null {
  if (tab === "documents") return base.document_count ?? 0;
  if (tab === "sources") return (base.sources ?? []).length;
  return null;
}

/** Where a tile or a health line leads: a tab of the page, the documents filtered or one of them open. */
export function linksOf(base: KnowledgeBase, pathname: string): KnowledgeLinks {
  return {
    document: (id) =>
      `${pathname}?tab=documents&document=${encodeURIComponent(id)}`,
    place: (place) => {
      if (place === "failed" || place === "working")
        return `${pathname}?tab=documents&status=${place}`;
      if (place === "conflicts") return `${pathname}?tab=quality`;
      // A base served as files has no index tab: its eval is a sentence of the health card.
      if (place === "search")
        return `${pathname}?tab=${base.serving_mode === "index" ? "index" : "quality"}`;
      return `${pathname}?tab=${place}`;
    },
  };
}

/**
 * One knowledge base, in tabs (owner request, 2026-12-22: "a heavy one-page, and above all very long").
 * Above the tabs, always: the name, the description and the Edit button of whoever may edit it
 * (`KnowledgeProperties`), and whether the base can be used now (a status banner). Then one section at a
 * time, its name in the address so a link opens it: the overview (four measures that lead to what they
 * measure, S88-23, who uses it, how runs read it, the principles skill), the documents, the sources, the quality (health and conflicts), the index (an `index`
 * base only) and the access. An unknown or unavailable tab opens the overview. Shown by the
 * organisation's registry (`/knowledge/<kb>`) and inside a project (`/p/<p>/knowledge/<kb>`, S39-14):
 * `back` says where the crumb leads, `headingLevel` keeps one h1 per page (a project's layout already
 * prints the project name as the h1).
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
  const pathname = usePathname() ?? "";
  const requested = useSearchParams()?.get("tab") ?? null;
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
  const [error, setError] = useState<string | null>(null);
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["knowledge-base", org, slug] }),
      client.invalidateQueries({
        queryKey: ["knowledge-documents", org, slug],
      }),
    ]);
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
  if (base.error) return <ErrorNote>{String(base.error)}</ErrorNote>;
  if (!base.data) return <Empty>{t("partsA.knowledgeBase.reading")}</Empty>;
  const data = base.data;
  const can = permissionsOf(data);
  const external = isExternal(data);
  // The server's sentence for what this person may not do: shown where the gesture would be.
  const why = data.cannot_reason ?? undefined;
  const offered = tabsOf(data);
  const links = linksOf(data, pathname);
  const tab: KnowledgeTab = offered.includes(requested as KnowledgeTab)
    ? (requested as KnowledgeTab)
    : "overview";
  return (
    <div className="space-y-6">
      <section
        className="space-y-2"
        aria-label={data.name}
        data-testid="knowledge-top"
      >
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
            <span data-verbatim>{data.name}</span>
          </Heading>
          <span className="font-mono text-xs text-ink-muted">{data.slug}</span>
        </div>
        <KnowledgeProperties
          // A save (or another tab's) changes the base: the form opens again on what the server holds.
          key={`${data.slug}-${data.name}-${data.description ?? ""}`}
          org={org}
          base={data}
          canEdit={can.edit}
        />
      </section>
      <KnowledgeStatusBanner base={data} />
      {error && <ErrorNote>{error}</ErrorNote>}
      <Tabs
        aria-label={t("partsA.knowledgeBase.sections", { name: data.name })}
        data-testid="knowledge-tabs"
      >
        {offered.map((one) => {
          const count = countOf(data, one);
          return (
            <Link
              key={one}
              href={one === "overview" ? pathname : `${pathname}?tab=${one}`}
              aria-current={one === tab ? "page" : undefined}
              className={tabClasses(one === tab)}
              scroll={false}
            >
              {t(TAB_LABELS[one])}
              {count !== null && (
                <span className="font-mono text-xs tabular-nums text-ink-muted">
                  {count}
                </span>
              )}
            </Link>
          );
        })}
      </Tabs>
      {tab === "overview" &&
        (external ? (
          <>
            <KnowledgeUsedBy base={data} />
            <KnowledgeExternal
              org={org}
              base={data}
              canEdit={can.widen}
              onChange={() => void refresh()}
            />
          </>
        ) : (
          <>
            <KnowledgeIndicators base={data} links={links} />
            <div className="grid gap-6 lg:grid-cols-2">
              <KnowledgeUsedBy base={data} />
              <KnowledgeServing
                base={data}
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
                    <span>{distillationLabel(data.distillation)}</span>
                    {data.distillation?.skill ? (
                      <Link
                        href={skillHref(String(data.distillation.skill))}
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
                        distillation={data.distillation}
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
          </>
        ))}
      {tab === "documents" && (
        <>
          {/* OCR (ADR 0354) reads the files of a built-in base: an external one has no `ocr`. */}
          {data.ocr && (
            <KnowledgeOcr
              org={org}
              base={data}
              canEdit={can.edit}
              onChange={() => void refresh()}
            />
          )}
          <KnowledgeDocuments
            org={org}
            slug={slug}
            base={data}
            onChange={refresh}
          />
        </>
      )}
      {tab === "sources" && (
        <KnowledgeSources
          org={org}
          slug={slug}
          sources={data.sources ?? []}
          onChange={() => void refresh()}
          canEdit={can.edit}
        />
      )}
      {tab === "quality" && (
        <>
          <KnowledgeHealthCard
            org={org}
            slug={slug}
            base={data}
            canEdit={can.edit}
            why={why}
            onIndexed={(indexed) =>
              void act(() => api.updateKnowledgeBase(org, slug, { indexed }))
            }
            links={links}
            onConvert={(id) =>
              void act(() => api.convertKnowledgeDocument(org, slug, id))
            }
          />
          <KnowledgeConflictsCard
            org={org}
            slug={slug}
            base={data}
            canEdit={can.edit}
            onChanged={() => void refresh()}
          />
        </>
      )}
      {tab === "index" && (
        <KnowledgeIndex
          org={org}
          base={data}
          onChange={() => void refresh()}
          canEdit={can.edit}
        />
      )}
      {tab === "access" && (
        <>
          <KnowledgeAccess
            org={org}
            base={data}
            onChange={() => void refresh()}
          />
          {/* The base's data class (S106-19) is set beside who may read it. */}
          <KnowledgeDataClass
            org={org}
            base={data}
            onChange={() => void refresh()}
          />
        </>
      )}
    </div>
  );
}
