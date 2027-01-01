// SPDX-License-Identifier: Apache-2.0
/**
 * The Markdown the platform draws, as React elements and never as HTML (ADR 0049): the part that says
 * nothing, so it has no catalogue of messages and the pages under `/a/` may import it (S112-31).
 * `markdown-view.tsx` is the console's view of it, with its words and its Copy button.
 */
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface MarkdownContext {
  /** A `[label](url)`: the link to draw, or null to keep the label as text. Absent: nothing is linked. */
  link?: (url: string, label: string, key: number) => ReactNode | null;
  sources?: ReadonlySet<number>;
  idPrefix: string;
  sourceLabel: (n: number) => string;
  prose: boolean;
  /** A fenced block in prose; absent: a plain `<pre>`. */
  codeBlock?: (code: string, language: string, key: number) => ReactNode;
}

function inline(text: string, context: MarkdownContext): ReactNode[] {
  const { link, sources, idPrefix, sourceLabel, prose } = context;
  const parts: ReactNode[] = [];
  const pattern = new RegExp(
    [
      "`[^`]+`",
      "\\*\\*[^*]+\\*\\*",
      "\\*[^*]+\\*",
      ...(link ? ["\\[[^\\]]+\\]\\([^)\\s]+\\)"] : []),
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
      const found = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token)!;
      const label = found[1]!;
      parts.push(link?.(found[2]!, label, match.index) ?? label);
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
  context: MarkdownContext,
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
  context: MarkdownContext,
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

export function markdownBlocks(
  text: string,
  context: MarkdownContext,
): ReactNode[] {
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
      if (context.prose && context.codeBlock) {
        out.push(context.codeBlock(code.join("\n"), language, key));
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
    // A marker no branch above took (a line separator inside it): read as text, never looped on.
    if (paragraph.length === 0) paragraph.push(lines[index++]!);
    out.push(<p key={key}>{inline(paragraph.join(" "), context)}</p>);
  }
  return out;
}
