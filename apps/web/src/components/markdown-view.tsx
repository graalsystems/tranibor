// SPDX-License-Identifier: Apache-2.0
"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import {
  markdownBlocks,
  type MarkdownContext,
} from "@/components/markdown-blocks";
import { useMessages } from "@/lib/i18n";

/**
 * Markdown written by an agent (or shipped with the platform: the setup procedures), rendered by
 * building React elements — never by injecting HTML: the text is not the console's, and the console
 * must not run it (ADR 0049). Headings, paragraphs, bullet and numbered lists (an item may wrap onto
 * indented lines and carry a nested list or an indented fenced block), fenced code, `code`, **bold**
 * and *emphasis*; anything else stays as text. Headings start at level 3, under the card's own title.
 *
 * Links are text unless the caller allows them: with `links`, a `[label](url)` whose url is `https:`
 * and in that list becomes a link that opens in a new tab; any other stays as its label, never as a
 * link. `links="safe"` links any url `safeHref` accepts (`https:` or a path of this console). Without `links` nothing is ever linked and the text is shown as written.
 *
 * Tables (a header row, a `---` row, then rows) are rendered as tables. With `sources`, a `[n]` that names
 * one of them becomes a superscript link to its line in the list below the answer (`#<idPrefix>source-n`).
 *
 * `prose` sets the type for reading a long answer (S63-91): a larger body with more leading, headings that
 * stand out, tables with a header band, zebra rows and their own horizontal scroll, code blocks on a sunken
 * ground with a Copy button, and `[n]` as a small numbered pill.
 */
export interface MarkdownSource {
  n: number;
}

export function MarkdownView({
  text,
  links,
  sources,
  idPrefix = "",
  sourceLabel,
  prose = false,
}: {
  text: string;
  links?: readonly string[] | "safe";
  sources?: readonly MarkdownSource[];
  idPrefix?: string;
  sourceLabel?: (n: number) => string;
  prose?: boolean;
}) {
  const { t } = useMessages();
  const context: MarkdownContext = {
    link: links
      ? (url, label, key) =>
          isAllowed(url, links) ? (
            <a
              key={key}
              href={url}
              {...(url.startsWith("/")
                ? {}
                : { target: "_blank", rel: "noopener noreferrer" })}
              className="underline"
            >
              {label}
            </a>
          ) : null
      : undefined,
    codeBlock: (code, language, key) => (
      <CodeBlock key={key} code={code} language={language} />
    ),
    sources: sources ? new Set(sources.map((s) => s.n)) : undefined,
    idPrefix,
    sourceLabel: sourceLabel ?? ((n) => t("partsB.markdownView.source", { n })),
    prose,
  };
  return (
    <div
      className={prose ? "space-y-3 text-[15px] leading-7 text-ink break-words" : "space-y-2 text-sm"}
      data-testid="markdown-view"
    >
      {markdownBlocks(text, context)}
    </div>
  );
}

/** A url that is safe to put in an `href`: `https:`, or a path of this console (never `//host`, never a script). */
export function safeHref(url: string): string | null {
  if (url.startsWith("/") && !url.startsWith("//") && !url.includes("\\"))
    return url;
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

function isAllowed(url: string, links: readonly string[] | "safe"): boolean {
  if (links === "safe") return safeHref(url) !== null;
  if (!links.includes(url)) return false;
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

/** A fenced block in prose: its language, a Copy button, and the code on a sunken ground that scrolls sideways. */
function CodeBlock({ code, language }: { code: string; language: string }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);
  const label = copied
    ? t("partsB.markdownView.codeCopied")
    : t("partsB.markdownView.copyCode");
  return (
    <div className="overflow-hidden rounded-md border border-line bg-surface-sunken">
      <div className="flex h-8 items-center justify-between border-b border-line pr-1 pl-3 text-xs text-ink-muted">
        <span className="font-mono" data-verbatim>
          {language}
        </span>
        <button
          type="button"
          aria-label={label}
          onClick={() => {
            void navigator.clipboard
              ?.writeText(code)
              .then(() => setCopied(true));
          }}
          className="inline-flex h-6 items-center gap-1 rounded px-1.5 hover:bg-surface-muted hover:text-ink"
        >
          {copied ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}
          <span aria-hidden>{label}</span>
        </button>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-[13px] leading-6">
        <code>{code}</code>
      </pre>
    </div>
  );
}
