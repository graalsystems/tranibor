// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A knowledge base's health (S88-03, S88-10, ADR 0346 §1): what the platform can prove is wrong, one line
 * per defect with the documents it counts. No score and no "good" colour: a line at zero is folded away.
 * The lines above zero come in three groups (S88-23): what blocks, what could be better, what is only a
 * fact. Each one leads to what it counts: a document opens, a failure says why, where its original is and
 * whether converting again can repair it; a group of documents opens the filtered list, a source its tab.
 */
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { KnowledgeBase, KnowledgeHealth, KnowledgeHealthItem, KnowledgeHealthLine } from "@/lib/types";

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** The lines the console knows by their code: a code it does not know yet reads in the API's English. */
const LINES: ReadonlySet<string> = new Set([
  "failed",
  "index_failed",
  "converting",
  "warnings",
  "no_outline",
  "deprecated",
  "draft",
  "stale",
  "near_duplicates",
  "unsigned",
  "sources_failing",
  "sources_overdue",
  "left_out",
  "not_in_eval",
  "conflicts_open",
]);
const NOTES: ReadonlySet<string> = new Set(["no_outline", "near_duplicates"]);

/** A line's label in the reader's language, keyed by its stable code (`key`). */
export function lineLabel(line: KnowledgeHealthLine, t: Translate): string {
  return LINES.has(line.key) ? t(`partsA.knowledgeHealth.line.${line.key}` as MessageKey) : line.label;
}

/** A line's note in the reader's language. The near-duplicate threshold is the API's (`70%` in its note). */
export function lineNote(line: KnowledgeHealthLine, t: Translate): string | null {
  if (!line.note) return null;
  if (!NOTES.has(line.key)) return line.note;
  if (line.key !== "near_duplicates") return t(`partsA.knowledgeHealth.note.${line.key}` as MessageKey);
  const threshold = /(\d+)\s?%/.exec(line.note)?.[1];
  return threshold === undefined
    ? line.note
    : t("partsA.knowledgeHealth.note.near_duplicates", { threshold: `${threshold} %` });
}

/** Where a line or a tile leads on the base's page: the documents (all, or those in one state), or another tab. */
export type KnowledgePlace = "documents" | "failed" | "working" | "sources" | "conflicts" | "search";

/** The addresses of the base's page, organisation-wide or inside a project: one per place, one per document. */
export interface KnowledgeLinks {
  place: (place: KnowledgePlace) => string;
  document: (id: string) => string;
}

/** The lines that lead somewhere as a whole; the others open their documents one by one. The conflicts are the card below. */
const PLACES: Readonly<Record<string, KnowledgePlace>> = {
  failed: "failed",
  index_failed: "failed",
  converting: "working",
  sources_failing: "sources",
  sources_overdue: "sources",
  left_out: "sources",
};
/** The lines whose items are not documents: a source's, its file's or a conflict's id opens no document. */
const NOT_DOCUMENTS: ReadonlySet<string> = new Set(["sources_failing", "sources_overdue", "left_out", "conflicts_open"]);
/** Up to this many items, a blocking line is open from the start. */
const OPEN_UP_TO = 10;

/** The documents an item stands for: one, or the two of a near-duplicate pair (`a|b`, `a ≈ b (0.86)`). */
export function documentsOf(line: KnowledgeHealthLine, item: KnowledgeHealthItem): { id: string; name: string }[] {
  if (NOT_DOCUMENTS.has(line.key)) return [];
  const [first, second] = item.id.split("|");
  const [nameA, nameB] = item.name.split(" ≈ ");
  return first && second && nameA && nameB
    ? [
        { id: first, name: nameA },
        { id: second, name: nameB },
      ]
    : [{ id: item.id, name: item.name }];
}

/** The eval's part of the report, in one sentence. */
export function evalLine(evaluation: KnowledgeHealth["eval"], t: Translate): string {
  if (!evaluation.questions) return t("partsA.knowledgeHealth.eval.none");
  const asked = t(
    evaluation.questions === 1
      ? "partsA.knowledgeHealth.eval.questions.one"
      : "partsA.knowledgeHealth.eval.questions.many",
    { count: evaluation.questions },
  );
  if (!evaluation.ran_at) return t("partsA.knowledgeHealth.eval.neverRun", { asked });
  // A run on an index that held no passage measured no search: no score is shown (S88-32).
  if (evaluation.recall == null) return t("partsA.knowledgeHealth.eval.measuredNothing", { asked });
  const pct = (value: number | null | undefined) => (value == null ? "—" : `${Math.round(value * 100)} %`);
  const scores = t("partsA.knowledgeHealth.eval.scores", {
    asked,
    recall: pct(evaluation.recall),
    hit: pct(evaluation.hit_at_1),
  });
  return evaluation.outdated ? `${scores} ${t("partsA.knowledgeHealth.eval.outdated")}` : scores;
}

interface Gestures {
  links: KnowledgeLinks;
  /** Converts a failed document again; absent for who may not edit. */
  onConvert?: (id: string) => void;
}

function Item({ line, item, links, onConvert }: { line: KnowledgeHealthLine; item: KnowledgeHealthItem } & Gestures) {
  const { t } = useMessages();
  const documents = documentsOf(line, item);
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1" data-testid={`health-item-${item.id}`}>
      <span className="font-mono">
        {documents.length === 0
          ? item.name
          : documents.map((document, n) => (
              <span key={document.id}>
                {n > 0 && " ≈ "}
                <Link href={links.document(document.id)} className="underline hover:text-ink">
                  {document.name}
                </Link>
              </span>
            ))}
      </span>
      {item.source_url && (
        <a href={item.source_url} className="underline" target="_blank" rel="noreferrer">
          {t("partsA.knowledgeBase.atSource")}
        </a>
      )}
      {line.key === "failed" && onConvert && !item.needs_new_file && (
        <button type="button" className={buttonClasses("secondary", "sm")} onClick={() => onConvert(item.id)}>
          {t("partsA.knowledgeBase.convertAgain")}
        </button>
      )}
      {(item.error || item.needs_new_file) && (
        <span className="basis-full text-failed-ink">
          {item.needs_new_file ? t("partsA.knowledgeHealth.needsNewFile") : item.error}
        </span>
      )}
    </li>
  );
}

function Line({ line, links, onConvert }: { line: KnowledgeHealthLine } & Gestures) {
  const { t } = useMessages();
  const items = line.items ?? [];
  const [open, setOpen] = useState(line.level === "blocking" && line.count <= OPEN_UP_TO);
  const note = lineNote(line, t);
  const place = PLACES[line.key];
  return (
    <li data-testid={`health-${line.key}`} className="rounded border border-line px-3 py-2">
      <button
        type="button"
        aria-expanded={open}
        className="flex w-full items-baseline justify-between gap-3 text-left"
        onClick={() => setOpen(!open)}
      >
        <span>{lineLabel(line, t)}</span>
        <span className="font-mono text-sm">{line.count}</span>
      </button>
      {open && (
        <ul className="mt-2 space-y-1.5 text-xs text-ink-muted">
          {items.map((item) => (
            <Item key={item.id} line={line} item={item} links={links} onConvert={onConvert} />
          ))}
          {line.count > items.length && <li>{t("partsA.knowledgeHealth.more", { count: line.count - items.length })}</li>}
        </ul>
      )}
      {open && place && (
        <Link href={links.place(place)} className="mt-2 inline-block text-xs underline">
          {t(place === "sources" ? "partsA.knowledgeHealth.goSources" : "partsA.knowledgeHealth.goDocuments")}
        </Link>
      )}
      {note && <p className="mt-1 text-xs text-ink-muted">{note}</p>}
    </li>
  );
}

const LEVELS = [
  { level: "blocking", title: "partsA.knowledgeHealth.level.blocking" },
  { level: "improve", title: "partsA.knowledgeHealth.level.improve" },
  { level: "info", title: "partsA.knowledgeHealth.level.info" },
] as const satisfies readonly { level: KnowledgeHealthLine["level"]; title: MessageKey }[];

/** A line's group; a level this console does not know yet is shown rather than lost. */
const levelOf = (line: KnowledgeHealthLine): KnowledgeHealthLine["level"] =>
  LEVELS.some(({ level }) => level === line.level) ? line.level : "improve";

export function KnowledgeHealthCard({
  org,
  slug,
  base,
  canEdit,
  why,
  onIndexed,
  links,
  onConvert,
}: {
  org: string;
  slug: string;
  base: KnowledgeBase;
  canEdit: boolean;
  why?: string;
  onIndexed: (indexed: boolean) => void;
} & Gestures) {
  const { t } = useMessages();
  const health = useQuery({
    // A conversion that ends moves a document from one line to another without touching the base's row.
    queryKey: ["knowledge-health", org, slug, base.updated_at, base.documents_by_status],
    queryFn: () => api.getKnowledgeHealth(org, slug),
  });
  const lines = health.data?.lines ?? [];
  const found = lines.filter((line) => line.count > 0);
  const clean = lines.filter((line) => line.count === 0);
  return (
    <Card title={t("partsA.knowledgeHealth.title")}>
      <div className="space-y-3 text-sm" data-testid="knowledge-health">
        <p className="text-xs text-ink-muted">{t("partsA.knowledgeHealth.intro")}</p>
        {health.error ? <ErrorNote>{String(health.error)}</ErrorNote> : null}
        {health.data && (
          <>
            {found.length ? (
              LEVELS.map(({ level, title }) => {
                const lines = found.filter((line) => levelOf(line) === level);
                return lines.length ? (
                  <section key={level} className="space-y-1.5" data-testid={`health-level-${level}`}>
                    <h3 className="text-xs font-medium text-ink-muted">{t(title)}</h3>
                    <ul className="space-y-1.5">
                      {lines.map((line) => (
                        <Line key={line.key} line={line} links={links} onConvert={canEdit ? onConvert : undefined} />
                      ))}
                    </ul>
                  </section>
                ) : null;
              })
            ) : (
              <p data-testid="health-clean">{t("partsA.knowledgeHealth.clean", { count: clean.length })}</p>
            )}
            {found.length > 0 && clean.length > 0 && (
              <p className="text-xs text-ink-muted">
                {t("partsA.knowledgeHealth.cleanList", {
                  lines: clean.map((line) => lineLabel(line, t).toLowerCase()).join("; "),
                })}
              </p>
            )}
            <p className="text-xs" data-testid="health-eval">
              {t("partsA.knowledgeHealth.eval", { line: evalLine(health.data.eval, t) })}
            </p>
          </>
        )}
        {base.serving_mode === "files" && (
          <label className="flex items-start gap-2 border-t border-line pt-3 text-xs" title={canEdit ? undefined : why}>
            <input
              type="checkbox"
              aria-label={t("partsA.knowledgeHealth.indexLabel")}
              checked={Boolean(base.indexed)}
              disabled={!canEdit}
              onChange={(e) => onIndexed(e.target.checked)}
            />
            <span>{t("partsA.knowledgeHealth.index")}</span>
          </label>
        )}
      </div>
    </Card>
  );
}
