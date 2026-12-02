// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMessages } from "@/lib/i18n";

/** Words an end user never reads, dropped from the end of a field name: `project_slug` reads "Project". */
const TECHNICAL_TAIL = new Set(["slug", "id", "key", "uuid"]);

/** A field name in words: `unit_price` is "Unit price", `project_slug` is "Project", `a.b` is "A b". */
export function humanize(name: string): string {
  const words = name
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[\s_.\-/]+/)
    .filter(Boolean)
    .map((w) => w.toLowerCase());
  while (words.length > 1 && TECHNICAL_TAIL.has(words[words.length - 1]!)) words.pop();
  const text = words.join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export interface ChangeRow {
  label: string;
  value: string;
}

type Words = { none: string; yes: string; no: string };

function scalar(value: unknown, words: Words): string {
  if (value === null || value === undefined || value === "") return words.none;
  if (typeof value === "boolean") return value ? words.yes : words.no;
  return String(value);
}

/**
 * A change, or the arguments of a request, as rows of label and value: nested objects become rows of their own
 * ("Address city"), lists are joined with commas, and no row is ever a JSON text.
 */
export function changeRows(data: unknown, words: Words, prefix = ""): ChangeRow[] {
  if (data === null || typeof data !== "object") return [{ label: humanize(prefix), value: scalar(data, words) }];
  if (Array.isArray(data)) {
    if (data.every((item) => item === null || typeof item !== "object")) {
      return [{ label: humanize(prefix), value: data.map((item) => scalar(item, words)).join(", ") || words.none }];
    }
    return data.flatMap((item, at) => changeRows(item, words, `${prefix} ${at + 1}`));
  }
  const rows: ChangeRow[] = [];
  for (const [key, value] of Object.entries(data)) {
    const path = prefix ? `${prefix} ${key}` : key;
    rows.push(...changeRows(value, words, path));
  }
  return rows;
}

/** The rows of `data` as a definition list in the person's words. Nothing for an empty object. */
export function ChangeList({
  data,
  label,
  testId,
}: {
  data?: Record<string, unknown> | null;
  /** The accessible name of the list. */
  label?: string;
  testId?: string;
}) {
  const { t } = useMessages();
  if (!data || Object.keys(data).length === 0) return null;
  const rows = changeRows(data, { none: t("ask.changeNone"), yes: t("ask.changeYes"), no: t("ask.changeNo") });
  return (
    <dl
      aria-label={label}
      data-testid={testId}
      className="mt-1 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 rounded bg-surface-muted p-2 text-xs"
    >
      {rows.map((row, at) => (
        <div key={`${row.label}-${at}`} className="contents">
          <dt className="text-ink-muted">{row.label}</dt>
          <dd className="break-words">{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}
