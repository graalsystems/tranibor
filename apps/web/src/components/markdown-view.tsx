// SPDX-License-Identifier: Apache-2.0
"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";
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

interface Context {
  links?: readonly string[] | "safe";
  sources?: ReadonlySet<number>;
  idPrefix: string;
  sourceLabel: (n: number) => string;
  prose: boolean;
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
  const context: Context = {
    links,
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
      {blocks(text, context)}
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

function inline(text: string, context: Context): ReactNode[] {
  const { links, sources, idPrefix, sourceLabel, prose } = context;
  const parts: ReactNode[] = [];
  const pattern = new RegExp(
    [
      "`[^`]+`",
      "\\*\\*[^*]+\\*\\*",
      "\\*[^*]+\\*",
      ...(links ? ["\\[[^\\]]+\\]\\([^)\\s]+\\)"] : []),
      ...(sources ? ["\\[\\d{1,3}\\]"] : []),
    ].join("|"),
    "g",
  );
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("`"))
      parts.push(
        <code
          key={match.index}
          className={
            prose
              ? "rounded bg-surface-muted px-1 py-0.5 font-mono text-[0.86em]"
              : "font-mono text-[0.92em]"
          }
        >
          {token.slice(1, -1)}
        </code>,
      );
    else if (token.startsWith("**"))
      parts.push(<strong key={match.index}>{token.slice(2, -2)}</strong>);
    else if (/^\[\d+\]$/.test(token)) {
      const n = Number.parseInt(token.slice(1, -1), 10);
      if (sources?.has(n)) {
        parts.push(
          <sup key={match.index}>
            <a
              href={`#${idPrefix}source-${n}`}
              aria-label={sourceLabel(n)}
              className={
                prose
                  ? "ml-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-pill bg-surface-muted px-1 font-mono text-[10px] leading-none text-ink-muted no-underline hover:bg-primary-subtle hover:text-primary-text"
                  : undefined
              }
            >
              {prose ? n : token}
            </a>
          </sup>,
        );
      } else parts.push(token);
    } else if (token.startsWith("[")) {
      const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token)!;
      const label = link[1]!;
      const url = link[2]!;
      if (links && isAllowed(url, links)) {
        parts.push(
          <a
            key={match.index}
            href={url}
            {...(url.startsWith("/")
              ? {}
              : { target: "_blank", rel: "noopener noreferrer" })}
            className="underline"
          >
            {label}
          </a>,
        );
      } else parts.push(label);
    } else parts.push(<em key={match.index}>{token.slice(1, -1)}</em>);
    last = match.index + token.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const MARKER = /^(\s*)([-*]|\d+\.)\s+(.*)$/;

type Item = { text: string; children: ReactNode[] };

/** One list at the indentation of `lines[from]`, with the lists nested under its items. */
function list(
  lines: string[],
  from: number,
  key: number,
  context: Context,
): { node: ReactNode; next: number } {
  const first = MARKER.exec(lines[from]!)!;
  const base = first[1]!.length;
  const ordered = /\d/.test(first[2]!);
  const start = ordered ? Number.parseInt(first[2]!, 10) : undefined;
  const items: Item[] = [];
  let index = from;
  while (index < lines.length) {
    const line = lines[index]!;
    if (!line.trim()) {
      // A blank line inside a list: the list goes on only if the next thing is another item of it or deeper.
      let ahead = index + 1;
      while (ahead < lines.length && !lines[ahead]!.trim()) ahead += 1;
      const next = ahead < lines.length ? MARKER.exec(lines[ahead]!) : null;
      if (
        next &&
        next[1]!.length >= base &&
        (next[1]!.length > base || /\d/.test(next[2]!) === ordered)
      ) {
        index = ahead;
        continue;
      }
      break;
    }
    const marker = MARKER.exec(line);
    const indent = line.length - line.trimStart().length;
    if (marker && indent === base && /\d/.test(marker[2]!) === ordered) {
      items.push({ text: marker[3]!, children: [] });
      index += 1;
    } else if (marker && indent > base && items.length > 0) {
      const nested = list(
        lines,
        index,
        items[items.length - 1]!.children.length,
        context,
      );
      items[items.length - 1]!.children.push(nested.node);
      index = nested.next;
    } else if (
      !marker &&
      indent > base &&
      items.length > 0 &&
      line.trimStart().startsWith("```")
    ) {
      // A fenced block indented under an item (a step's command) belongs to the item, as code.
      const code: string[] = [];
      index += 1;
      while (index < lines.length && !lines[index]!.trimStart().startsWith("```"))
        code.push(lines[index++]!.slice(indent));
      index += 1;
      const item = items[items.length - 1]!;
      item.children.push(
        <pre
          key={`code-${item.children.length}`}
          className="my-1 overflow-x-auto border border-line p-2 font-mono text-xs"
        >
          {code.join("\n")}
        </pre>,
      );
    } else if (!marker && indent > base && items.length > 0) {
      items[items.length - 1]!.text += ` ${line.trim()}`;
      index += 1;
    } else break;
  }
  const List = ordered ? "ol" : "ul";
  const node = (
    <List
      key={key}
      start={start && start !== 1 ? start : undefined}
      className={cn(
        ordered ? "list-decimal pl-5" : "list-disc pl-5",
        context.prose && "space-y-1 pl-6 marker:text-ink-subtle",
      )}
    >
      {items.map((item, n) => (
        <li key={n}>
          {inline(item.text, context)}
          {item.children}
        </li>
      ))}
    </List>
  );
  return { node, next: index };
}

// One dash is enough, as on GitHub and on the documentation site (`| :-- |`).
const DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function cells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function isTableStart(lines: string[], index: number): boolean {
  const head = lines[index]!;
  const divider = lines[index + 1];
  return (
    head.includes("|") &&
    divider !== undefined &&
    divider.includes("-") &&
    DIVIDER.test(divider) &&
    cells(divider).length === cells(head).length
  );
}

function tableAt(
  lines: string[],
  from: number,
  key: number,
  context: Context,
): { node: ReactNode; next: number } {
  const head = cells(lines[from]!);
  const align = cells(lines[from + 1]!).map((d) =>
    d.startsWith(":") && d.endsWith(":")
      ? "center"
      : d.endsWith(":")
        ? "right"
        : "left",
  );
  const rows: string[][] = [];
  let index = from + 2;
  while (
    index < lines.length &&
    lines[index]!.trim() &&
    lines[index]!.includes("|")
  )
    rows.push(cells(lines[index++]!));
  const style = (n: number) => ({
    textAlign: align[n] as "left" | "center" | "right",
  });
  const prose = context.prose;
  const node = (
    <div
      key={key}
      className={prose ? "overflow-x-auto rounded-md border border-line" : "overflow-x-auto"}
    >
      <table
        className={cn(
          "min-w-full border-collapse text-left",
          prose && "text-sm leading-6",
        )}
      >
        <thead>
          <tr>
            {head.map((cell, n) => (
              <th
                key={n}
                style={style(n)}
                className={
                  prose
                    ? "border-b border-line bg-surface-muted px-3 py-2 font-semibold whitespace-nowrap text-ink"
                    : "border border-line px-2 py-1 font-semibold text-ink"
                }
              >
                {inline(cell, context)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr
              key={r}
              className={prose ? "even:bg-surface-muted/50" : undefined}
            >
              {head.map((_, n) => (
                <td
                  key={n}
                  style={style(n)}
                  className={
                    prose
                      ? cn(
                          "border-t border-line px-3 py-2 align-top",
                          // a short cell (a key, a date, a status) stays on one line; the table scrolls instead
                          (row[n] ?? "").length <= 24 && "whitespace-nowrap",
                        )
                      : "border border-line px-2 py-1"
                  }
                >
                  {inline(row[n] ?? "", context)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  return { node, next: index };
}

function blocks(text: string, context: Context): ReactNode[] {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const out: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index]!;
    const key = out.length;
    if (line.startsWith("```")) {
      const code: string[] = [];
      const language = line.slice(3).trim();
      index += 1;
      while (index < lines.length && !lines[index]!.startsWith("```"))
        code.push(lines[index++]!);
      index += 1;
      if (context.prose) {
        out.push(
          <CodeBlock key={key} code={code.join("\n")} language={language} />,
        );
        continue;
      }
      out.push(
        <pre
          key={key}
          className="overflow-x-auto border border-line p-2 font-mono text-xs"
        >
          {code.join("\n")}
        </pre>,
      );
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      const level = Math.min(6, heading[1]!.length + 2);
      const Tag = `h${level}` as "h3" | "h4" | "h5" | "h6";
      out.push(
        <Tag
          key={key}
          className={
            !context.prose
              ? "font-semibold text-ink"
              : level === 3
                ? "pt-3 text-lg leading-7 font-semibold text-ink first:pt-0"
                : level === 4
                  ? "pt-2 text-base font-semibold text-ink first:pt-0"
                  : "pt-1 text-[15px] font-semibold text-ink first:pt-0"
          }
        >
          {inline(heading[2]!, context)}
        </Tag>,
      );
      index += 1;
      continue;
    }
    if (isTableStart(lines, index)) {
      const table = tableAt(lines, index, key, context);
      out.push(table.node);
      index = table.next;
      continue;
    }
    if (MARKER.test(line)) {
      const result = list(lines, index, key, context);
      out.push(result.node);
      index = result.next;
      continue;
    }
    if (!line.trim()) {
      index += 1;
      continue;
    }
    const paragraph: string[] = [];
    while (
      index < lines.length &&
      lines[index]!.trim() &&
      !/^(#{1,6}\s|```|\s*([-*]|\d+\.)\s+)/.test(lines[index]!) &&
      !isTableStart(lines, index)
    ) {
      paragraph.push(lines[index++]!);
    }
    out.push(<p key={key}>{inline(paragraph.join(" "), context)}</p>);
  }
  return out;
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
