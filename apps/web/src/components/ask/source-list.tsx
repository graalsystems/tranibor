// SPDX-License-Identifier: Apache-2.0
"use client";

import { FileText, Globe, Package, Paperclip, Play, Ticket } from "lucide-react";
import type { AgentReach, AgentSource } from "@/lib/assistants-api";
import { safeHref } from "@/components/markdown-view";
import { cn } from "@/lib/cn";
import { CATALOGUES, useMessages, type MessageKey } from "@/lib/i18n";

const KIND_ICON: Record<AgentSource["kind"], typeof FileText> = {
  work_item: Ticket,
  run: Play,
  artifact: Package,
  document: FileText,
  web: Globe,
  file: Paperclip,
};

/** Where a source lives, in a few characters: a web page's host, else the console's path. */
function placeOf(href: string | null): string | null {
  if (!href) return null;
  if (href.startsWith("/")) return href;
  try {
    return new URL(href).host;
  } catch {
    return null;
  }
}

/**
 * What the answer read, numbered as the `[n]` in its text, as a row of compact chips (S63-91): the number, the
 * title cut to fit, and a card with the whole title and where it lives on hover or focus. A link is made only
 * when its address is safe.
 */
export function SourceList({ sources, idPrefix = "" }: { sources: readonly AgentSource[]; idPrefix?: string }) {
  const { t } = useMessages();
  if (sources.length === 0) return null;
  return (
    <ol className="flex flex-wrap gap-1.5 text-xs" aria-label={t("ask.sources")}>
      {sources.map((source) => (
        <SourceChip key={source.n} source={source} id={`${idPrefix}source-${source.n}`} />
      ))}
    </ol>
  );
}

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

const isKey = (key: string): key is MessageKey => Object.prototype.hasOwnProperty.call(CATALOGUES.en, key);

/**
 * A source's title in the person's language (S63-94): the server's `title_key` and `params`, said by the
 * catalogue ("What waits for you", "Project {project}"). A title that is the thing's own name (a ticket, a
 * page) has no key, and a key this console does not know (a newer server) or a journal row written before
 * the keys falls back to `title`, in English.
 */
export function sourceTitle(source: Pick<AgentSource, "title" | "title_key" | "params">, t: Translate): string {
  const key = source.title_key;
  if (!key || !isKey(key)) return source.title;
  const params = { ...(source.params ?? {}) };
  // A run's status is a code (`succeeded`): said in words when the catalogue has them (S63-113).
  const status = params.status ? `ask.source.status.${params.status}` : "";
  if (status && isKey(status)) params.status = t(status);
  return t(key, params);
}

function SourceChip({ source, id }: { source: AgentSource; id: string }) {
  const { t } = useMessages();
  const title = sourceTitle(source, t);
  const href = safeHref(source.url);
  const Icon = KIND_ICON[source.kind] ?? FileText;
  const place = placeOf(href);
  return (
    <li id={id} className="group/src relative scroll-mt-24">
      <span className="inline-flex h-7 max-w-[18rem] items-center gap-1.5 rounded-pill border border-line bg-surface pr-2.5 pl-1 text-ink transition-colors hover:border-line-strong hover:bg-surface-muted group-target/src:border-primary group-target/src:bg-primary-subtle">
        <span
          className="inline-flex size-5 shrink-0 items-center justify-center rounded-pill bg-surface-muted font-mono text-[10px] tabular-nums text-ink-muted"
          aria-label={t("ask.sourceN", { n: source.n })}
        >
          {source.n}
        </span>
        <Icon size={12} aria-hidden className="shrink-0 text-ink-subtle" />
        {href ? (
          <a
            href={href}
            {...(href.startsWith("/") ? {} : { target: "_blank", rel: "noopener noreferrer" })}
            className="truncate text-ink no-underline hover:underline focus-visible:underline"
          >
            {title}
          </a>
        ) : (
          <span className="truncate">{title}</span>
        )}
        {source.version ? <span className="shrink-0 text-ink-subtle">v{source.version}</span> : null}
      </span>
      {/* The card repeats the whole title and says where the source lives, from attributes: CSS draws it on hover
          and focus, so no script runs and the title is not read twice. */}
      <span
        aria-hidden
        data-testid="source-card"
        data-title={title}
        data-place={place ?? ""}
        className={cn(
          "raised pointer-events-none absolute bottom-full left-0 z-30 mb-1.5 hidden w-72 max-w-[80vw] rounded-md border border-line p-3 text-xs break-words shadow-raised",
          "group-hover/src:block group-has-[:focus-visible]/src:block",
          "before:block before:font-medium before:text-ink before:content-[attr(data-title)]",
          "after:mt-0.5 after:block after:truncate after:text-ink-muted after:content-[attr(data-place)]",
        )}
      />
    </li>
  );
}

/** The sources of a turn as they arrive: the same number is the same source. */
export function withSource(sources: readonly AgentSource[], source: AgentSource): AgentSource[] {
  return [...sources.filter((s) => s.n !== source.n), source].sort((a, b) => a.n - b.n);
}

/** The coverage line under an answer, from what the server counted: `Searched: 3 projects, 5 knowledge bases`. */
export function ReachLine({ reach }: { reach?: AgentReach | null }) {
  const { t } = useMessages();
  if (!reach) return null;
  const parts: string[] = [];
  const add = (n: number | undefined, many: "ask.reachProjects" | "ask.reachWorkItems" | "ask.reachBases" | "ask.reachWebPages", one: "ask.reachProjectsOne" | "ask.reachWorkItemsOne" | "ask.reachBasesOne" | "ask.reachWebPagesOne") => {
    if (n && n > 0) parts.push(n === 1 ? t(one) : t(many, { n }));
  };
  add(reach.projects, "ask.reachProjects", "ask.reachProjectsOne");
  add(reach.work_items, "ask.reachWorkItems", "ask.reachWorkItemsOne");
  add(reach.bases, "ask.reachBases", "ask.reachBasesOne");
  add(reach.web_pages, "ask.reachWebPages", "ask.reachWebPagesOne");
  if (parts.length === 0) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid="reach-line">
      {t("ask.searched", { what: parts.join(", ") })}
    </p>
  );
}
