// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import Link from "next/link";
import { MarkdownView } from "@/components/markdown-view";
import { Card, StateBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { libelleDeCode, toSentenceCase } from "@/lib/format";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { WorkItemDto } from "@/lib/types";

const english: Translate = (key, values) => translate("en", key, values);

/** A work item named in a request, found in the project by its key. */
export type NamedItem = Pick<
  WorkItemDto,
  "id" | "tracker_key" | "title" | "state" | "state_display" | "state_outcome"
>;

/** A tracker key as people write it: `LEARNING-4`, `FON-276`. */
const KEY = /\b[A-Z][A-Z0-9_]*-\d+\b/g;
const KEYS_ONLY = /^\s*[A-Z][A-Z0-9_]*-\d+(\s*,\s*[A-Z][A-Z0-9_]*-\d+)*\s*$/;

/**
 * The keys a field's value is made of, when it is only keys (`"LEARNING-6, LEARNING-12"`, or a list of
 * them); `null` for any other value, which is shown as written.
 */
export function keysOfField(value: unknown): string[] | null {
  const parts = Array.isArray(value) ? value : [value];
  if (parts.length === 0) return null;
  const keys: string[] = [];
  for (const part of parts) {
    if (typeof part !== "string" || !KEYS_ONLY.test(part)) return null;
    keys.push(...(part.match(KEY) ?? []));
  }
  return keys;
}

/** Every key a request names, in its fields and its text, once each and in order. */
export function keysOfRequest(
  body: string | null | undefined,
  fields: Record<string, unknown> | null | undefined,
): string[] {
  const keys = Object.values(fields ?? {}).flatMap((v) => keysOfField(v) ?? []);
  keys.push(...((body ?? "").match(KEY) ?? []));
  return [...new Set(keys)];
}

/**
 * The text with each key of a known work item turned into a link to its page. A key already inside a
 * Markdown link, or inside `code`, is left as it is.
 */
export function linkKeys(
  text: string,
  items: ReadonlyMap<string, NamedItem>,
  slug: string,
): string {
  if (items.size === 0) return text;
  return text.replace(
    /`[^`]*`|\[[^\]]*\]\([^)]*\)|\b[A-Z][A-Z0-9_]*-\d+\b/g,
    (token) => {
      const item = items.get(token);
      return item ? `[${token}](/p/${slug}/items/${item.id})` : token;
    },
  );
}

/**
 * The request itself (S55-05): what was asked when the ticket was filed — its text, then its fields. A
 * field is labelled with the title its workflow gives it (`titles`, from `metadata.inputs`, S55-14), else
 * with its name, humanised.
 *
 * With `slug`, the other work items the request names (`Depends on: LEARNING-4`, a key in its text) are
 * looked up in the project: a field made of keys lists them as links with their title and their state —
 * whether what it depends on is finished is read here, not by opening each one — and a key in the text
 * links to its page. The text's own `https:` links open in a new tab. A key the project does not know
 * stays text.
 */
export function RequestCard({
  body,
  fields,
  titles = {},
  slug,
  self,
}: {
  body?: string | null;
  fields?: Record<string, unknown> | null;
  titles?: Record<string, string>;
  slug?: string;
  /** The ticket's own key: it is never looked up, nor linked to itself. */
  self?: string;
}) {
  const keys = keysOfRequest(body, fields).filter((k) => k !== self);
  if (slug && keys.length > 0)
    return (
      <FoundRequest
        slug={slug}
        keys={keys}
        body={body}
        fields={fields}
        titles={titles}
      />
    );
  return <RequestView body={body} fields={fields} titles={titles} />;
}

function FoundRequest({
  slug,
  keys,
  ...request
}: {
  slug: string;
  keys: string[];
  body?: string | null;
  fields?: Record<string, unknown> | null;
  titles: Record<string, string>;
}) {
  const found = useQueries({
    queries: keys.map((key) => ({
      queryKey: ["item-by-key", slug, key],
      queryFn: async (): Promise<NamedItem | null> => {
        const page = await api.workItems(slug, { q: key, limit: "5" });
        return page.items.find((item) => item.tracker_key === key) ?? null;
      },
      staleTime: 30_000,
      retry: false,
    })),
  });
  const items = new Map<string, NamedItem>();
  for (const query of found)
    if (query.data) items.set(query.data.tracker_key, query.data);
  return <RequestView {...request} slug={slug} items={items} />;
}

function RequestView({
  body,
  fields,
  titles,
  slug,
  items = new Map(),
}: {
  body?: string | null;
  fields?: Record<string, unknown> | null;
  titles: Record<string, string>;
  slug?: string;
  items?: ReadonlyMap<string, NamedItem>;
}) {
  const { t } = useMessages();
  const tracker = trackerOf(fields?.tracker, t);
  const entries = Object.entries(fields ?? {}).filter(
    ([name, value]) =>
      value !== null &&
      value !== undefined &&
      value !== "" &&
      !(Array.isArray(value) && value.length === 0) &&
      !(name === "tracker" && tracker),
  );
  const raw = body?.trim();
  const text = raw && slug ? linkKeys(raw, items, slug) : raw;
  return (
    <Card
      title={
        <span className="inline-flex items-center gap-2">
          <FileText aria-hidden className="size-4 text-ink-muted" />{" "}
          {t("workflow.request.title")}
        </span>
      }
      data-testid="request-card"
    >
      {!text && entries.length === 0 && !tracker ? (
        <p className="text-sm text-ink-muted">
          {t("workflow.request.titleOnly")}
        </p>
      ) : (
        <div className="space-y-4">
          {text && <LongText text={text} links="safe" />}
          {entries.length > 0 && (
            <dl
              className={cn(
                "grid grid-cols-[minmax(8rem,auto)_minmax(0,1fr)] items-baseline gap-x-4 gap-y-2 text-sm",
                text && "border-t border-line pt-4",
              )}
              aria-label={t("workflow.request.fields")}
            >
              {entries.map(([name, value]) => {
                const keys = keysOfField(value);
                return (
                  <div key={name} className="contents">
                    <dt className="text-ink-muted">
                      {toSentenceCase(titles[name] ?? libelleDeCode(name))}
                    </dt>
                    <dd data-verbatim className="min-w-0 break-words">
                      {keys && slug ? (
                        <ItemLinks keys={keys} items={items} slug={slug} />
                      ) : (
                        fieldValue(value, t)
                      )}
                    </dd>
                  </div>
                );
              })}
            </dl>
          )}
          {tracker && (
            <div className={cn((text || entries.length > 0) && "border-t border-line pt-4")}>
              <TrackerFacts tracker={tracker} />
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

/** The work items a field names, one per line: key, title and state, each a link to its page. */
function ItemLinks({
  keys,
  items,
  slug,
}: {
  keys: string[];
  items: ReadonlyMap<string, NamedItem>;
  slug: string;
}) {
  return (
    <ul className="space-y-1" data-testid="named-items">
      {keys.map((key) => {
        const item = items.get(key);
        if (!item)
          return (
            <li key={key} className="font-mono text-xs">
              {key}
            </li>
          );
        return (
          <li key={key} className="flex min-w-0 items-baseline gap-2">
            <Link
              href={`/p/${slug}/items/${item.id}`}
              className="min-w-0 truncate hover:underline"
            >
              <span className="font-mono text-xs text-ink-muted">{key}</span>{" "}
              <span className="text-primary-text">{item.title}</span>
            </Link>
            <span className="shrink-0">
              <StateBadge
                state={item.state}
                display={item.state_display}
                outcome={item.state_outcome}
              />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function fieldValue(value: unknown, t: Translate): string {
  if (Array.isArray(value))
    return value.map((v) => fieldValue(v, t)).join(", ");
  if (typeof value === "boolean")
    return value ? t("workflow.request.yes") : t("workflow.request.no");
  if (typeof value === "object" && value !== null)
    return Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(
        ([k, v]) => `${toSentenceCase(libelleDeCode(k))}: ${fieldValue(v, t)}`,
      )
      .join(" · ");
  return String(value);
}

type TrackerPerson = {
  display_name?: string | null;
  email?: string | null;
  account_id?: string | null;
};
type Tracker = {
  key?: string;
  kind?: string;
  labels: string[];
  creator: TrackerPerson | null;
  reporter: TrackerPerson | null;
  answers: [string, string][];
};

/** Jira's internal ordering key and other bookkeeping a person never filled in. */
const NOT_AN_ANSWER = new Set(["Rank"]);

/**
 * What the tracker knows about the ticket (`fields.tracker`, S51-04): who filed it, its labels and the
 * answers of its form. It was shown as one line of JSON; it is read as facts.
 */
export function trackerOf(
  value: unknown,
  t: Translate = english,
): Tracker | null {
  if (typeof value !== "object" || value === null || Array.isArray(value))
    return null;
  const raw = value as Record<string, unknown>;
  const person = (p: unknown): TrackerPerson | null =>
    typeof p === "object" && p !== null ? (p as TrackerPerson) : null;
  const answers = Object.entries((raw.answers as Record<string, unknown>) ?? {})
    .filter(
      ([name, v]) =>
        !NOT_AN_ANSWER.has(name) && v !== null && v !== undefined && v !== "",
    )
    .map(([name, v]): [string, string] => [name, fieldValue(v, t)]);
  return {
    key: typeof raw.key === "string" ? raw.key : undefined,
    kind: typeof raw.kind === "string" ? raw.kind : undefined,
    labels: Array.isArray(raw.labels) ? raw.labels.map(String) : [],
    creator: person(raw.creator),
    reporter: person(raw.reporter),
    answers,
  };
}

function personName(p: TrackerPerson | null): string | null {
  if (!p) return null;
  return p.display_name || p.email || null;
}

function TrackerFacts({ tracker }: { tracker: Tracker }) {
  const { t } = useMessages();
  const filedBy = personName(tracker.reporter);
  const createdBy = personName(tracker.creator);
  const tracked = [
    tracker.kind ? toSentenceCase(tracker.kind) : null,
    tracker.key,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <dl
      className="grid grid-cols-[minmax(8rem,auto)_1fr] gap-x-4 gap-y-1.5 text-sm"
      aria-label={t("workflow.request.trackerKnows")}
      data-testid="tracker-facts"
    >
      {tracked && (
        <div className="contents">
          <dt className="text-ink-muted">{t("workflow.request.tracker")}</dt>
          <dd>{tracked}</dd>
        </div>
      )}
      {filedBy && (
        <div className="contents">
          <dt className="text-ink-muted">{t("workflow.request.filedBy")}</dt>
          <dd>
            {filedBy}
            {createdBy && createdBy !== filedBy ? (
              <span className="text-ink-muted">
                {t("workflow.request.createdBy", { who: createdBy })}
              </span>
            ) : null}
          </dd>
        </div>
      )}
      {tracker.labels.length > 0 && (
        <div className="contents">
          <dt className="text-ink-muted">{t("workflow.request.labels")}</dt>
          <dd className="flex flex-wrap gap-1">
            {tracker.labels.map((label) => (
              <span
                key={label}
                className="rounded-pill border border-line px-2 py-0.5 font-mono text-xs"
              >
                {label}
              </span>
            ))}
          </dd>
        </div>
      )}
      {tracker.answers.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-ink-muted">{name}</dt>
          <dd data-verbatim className="min-w-0 break-words">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Past this many characters a text is folded: its beginning, and a button for the rest. */
export const FOLD_AFTER = 700;

/**
 * Markdown that may be long — a request, an agent's summary —: rendered as Markdown, never as one block
 * of raw text, and folded past a screenful so that what comes after it stays in sight.
 */
export function LongText({
  text,
  links,
}: {
  text: string;
  /** What `MarkdownView` links (`"safe"`: `https:` and this console's paths); nothing by default. */
  links?: "safe";
}) {
  const { t } = useMessages();
  if (text.length <= FOLD_AFTER) return <MarkdownView text={text} links={links} />;
  return (
    <details className="group">
      <summary className="cursor-pointer list-none [&::-webkit-details-marker]:hidden">
        <div className="relative max-h-48 overflow-hidden group-open:hidden">
          <MarkdownView text={text.slice(0, FOLD_AFTER)} links={links} />
          <div
            aria-hidden
            className="absolute inset-x-0 bottom-0 h-12 bg-gradient-to-t from-surface to-transparent"
          />
        </div>
        <span className="mt-2 inline-block text-sm text-primary-text underline group-open:hidden">
          {t("workflow.request.showAll")}
        </span>
        <span className="hidden text-sm text-primary-text underline group-open:inline">
          {t("workflow.request.showLess")}
        </span>
      </summary>
      <div className="mt-2">
        <MarkdownView text={text} links={links} />
      </div>
    </details>
  );
}
