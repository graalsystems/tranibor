// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Alert, ErrorNote, Input, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { linkableUrl } from "@/lib/knowledge";
import type { KnowledgeCitation, KnowledgeSearchResult } from "@/lib/types";

/**
 * One citation of a knowledge search. A citation with a `source_url` leads to the document at its source
 * (a new tab, never the opener): only an `http:` or `https:` address becomes a link, any other (a `javascript:`
 * one, a relative one) is shown as text, since the index is another system's and its addresses are not trusted.
 */
export function KnowledgeCitationView({
  hit,
  n,
}: {
  hit: KnowledgeCitation;
  n: number;
}) {
  const { t } = useMessages();
  const href = linkableUrl(hit.source_url);
  return (
    <li className="border-l-2 border-line pl-2" data-testid="knowledge-hit">
      <p>
        <span className="font-mono text-xs text-ink-muted">[{n}]</span>{" "}
        <strong>{hit.document}</strong>{" "}
        <span className="text-xs text-ink-muted">
          {hit.filename} —{" "}
          {hit.heading_path.join(" > ") || t("partsA.knowledgeIndex.top")}
        </span>
        {(hit.status === "draft" || hit.stale) && (
          <span className="text-xs text-warn" data-testid="knowledge-hit-lifecycle">
            {" · "}
            {[
              hit.status === "draft" && t("partsA.knowledgeIndex.draft"),
              hit.stale && t("partsA.knowledgeIndex.stale"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
      </p>
      <p className="whitespace-pre-wrap text-xs">{hit.excerpt}</p>
      {hit.source_url &&
        (href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs underline"
            data-testid="knowledge-hit-source"
          >
            {t("partsA.knowledgeIndex.atSource")}
          </a>
        ) : (
          <span
            className="break-all font-mono text-xs text-ink-muted"
            data-testid="knowledge-hit-source-text"
          >
            {t("partsA.knowledgeIndex.sourceAddress", {
              url: hit.source_url,
            })}
          </span>
        ))}
    </li>
  );
}

/**
 * The result of a search over knowledge: its citations, and, when the index of an external base did not
 * answer, a notice that names those bases and says the result is incomplete (`unavailable`): their passages
 * are missing, which does not prove the knowledge is silent. A result ranked by words alone (`lexical_only`,
 * #2854) says so.
 */
export function KnowledgeResult({ result }: { result: KnowledgeSearchResult }) {
  const { t } = useMessages();
  const missing = result.unavailable ?? [];
  return (
    <div className="space-y-2">
      {missing.length > 0 && (
        <Alert tone="warn">
          <span data-testid="knowledge-unavailable">
            {t("partsA.knowledgeIndex.unavailable", {
              bases: missing.join(", "),
            })}
          </span>
        </Alert>
      )}
      {result.lexical_only && (
        <Alert tone="warn">
          <span data-testid="knowledge-lexical-only">
            {t("partsA.knowledgeIndex.lexicalOnly")}
          </span>
        </Alert>
      )}
      <ol className="space-y-2" data-testid="knowledge-hits">
        {result.hits.length === 0 && (
          <li className="text-ink-muted">
            {t("partsA.knowledgeIndex.nothing")}
          </li>
        )}
        {result.hits.map((hit, n) => (
          <KnowledgeCitationView
            key={`${hit.knowledge_base}-${hit.document_id}-${n}`}
            hit={hit}
            n={n + 1}
          />
        ))}
      </ol>
    </div>
  );
}

/** The console's search of one base: a line to type in, and its result. */
export function KnowledgeSearch({
  org,
  slug,
  onSearched,
}: {
  org: string;
  slug: string;
  /** Called after a search, whatever its outcome: the page re-reads the base. */
  onSearched?: () => void;
}) {
  const { t } = useMessages();
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<KnowledgeSearchResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function search() {
    setError(null);
    setBusy(true);
    try {
      setResult(await api.searchKnowledgeBase(org, slug, query));
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.refused"),
      );
    } finally {
      setBusy(false);
    }
    onSearched?.();
  }
  return (
    <div className="space-y-3">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (query.trim()) void search();
        }}
      >
        <Input
          aria-label={t("partsA.knowledgeIndex.searchLabel")}
          className="min-w-0 flex-1"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("partsA.knowledgeIndex.searchPlaceholder")}
        />
        <button
          type="submit"
          className={buttonClasses("secondary", "sm")}
          disabled={busy}
        >
          {t("partsA.knowledgeIndex.search")}
        </button>
      </form>
      {error && <ErrorNote>{error}</ErrorNote>}
      {result && <KnowledgeResult result={result} />}
    </div>
  );
}
