// SPDX-License-Identifier: Apache-2.0
"use client";

import type { AgentSource } from "@/lib/assistants-api";
import { safeHref } from "@/components/markdown-view";
import { useMessages } from "@/lib/i18n";

/** What the answer read, numbered as the `[n]` in its text. A link is shown only when its address is safe. */
export function SourceList({ sources, idPrefix = "" }: { sources: readonly AgentSource[]; idPrefix?: string }) {
  const { t } = useMessages();
  if (sources.length === 0) return null;
  return (
    <ol className="space-y-0.5 text-xs" aria-label={t("ask.sources")}>
      {sources.map((source) => {
        const href = safeHref(source.url);
        return (
          <li key={source.n} id={`${idPrefix}source-${source.n}`} className="flex gap-1.5">
            <span className="text-ink-muted" aria-label={t("ask.sourceN", { n: source.n })}>
              [{source.n}]
            </span>
            {href ? (
              <a href={href} {...(href.startsWith("/") ? {} : { target: "_blank", rel: "noopener noreferrer" })} className="underline">
                {source.title}
              </a>
            ) : (
              <span>{source.title}</span>
            )}
            {source.version ? <span className="text-ink-muted">v{source.version}</span> : null}
          </li>
        );
      })}
    </ol>
  );
}

/** The sources of a turn as they arrive: the same number is the same source. */
export function withSource(sources: readonly AgentSource[], source: AgentSource): AgentSource[] {
  return [...sources.filter((s) => s.n !== source.n), source].sort((a, b) => a.n - b.n);
}
