// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A knowledge base's health (S88-03, S88-10, ADR 0346 §1): what the platform can prove is wrong, one line
 * per defect with the documents it counts. No score and no "good" colour: a line at zero is folded away,
 * a line above zero is shown as a fact to fix.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { KnowledgeBase, KnowledgeHealth, KnowledgeHealthLine } from "@/lib/types";

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** The lines the console knows by their code: a code it does not know yet reads in the API's English. */
const LINES: ReadonlySet<string> = new Set([
  "failed",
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
  const pct = (value: number | null | undefined) => (value == null ? "—" : `${Math.round(value * 100)} %`);
  const scores = t("partsA.knowledgeHealth.eval.scores", {
    asked,
    recall: pct(evaluation.recall),
    hit: pct(evaluation.hit_at_1),
  });
  return evaluation.outdated ? `${scores} ${t("partsA.knowledgeHealth.eval.outdated")}` : scores;
}

function Line({ line }: { line: KnowledgeHealthLine }) {
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const items = line.items ?? [];
  const note = lineNote(line, t);
  return (
    <li data-testid={`health-${line.key}`} className="rounded border border-line px-3 py-2">
      <button type="button" className="flex w-full items-baseline justify-between gap-3 text-left" onClick={() => setOpen(!open)}>
        <span>{lineLabel(line, t)}</span>
        <span className="font-mono text-sm">{line.count}</span>
      </button>
      {open && (
        <ul className="mt-2 space-y-0.5 text-xs text-ink-muted">
          {items.map((item) => (
            <li key={item.id} className="font-mono">
              {item.name}
            </li>
          ))}
          {line.count > items.length && <li>{t("partsA.knowledgeHealth.more", { count: line.count - items.length })}</li>}
        </ul>
      )}
      {note && <p className="mt-1 text-xs text-ink-muted">{note}</p>}
    </li>
  );
}

export function KnowledgeHealthCard({
  org,
  slug,
  base,
  canEdit,
  why,
  onIndexed,
}: {
  org: string;
  slug: string;
  base: KnowledgeBase;
  canEdit: boolean;
  why?: string;
  onIndexed: (indexed: boolean) => void;
}) {
  const { t } = useMessages();
  const health = useQuery({
    queryKey: ["knowledge-health", org, slug, base.updated_at, base.document_count],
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
              <ul className="space-y-1.5">
                {found.map((line) => (
                  <Line key={line.key} line={line} />
                ))}
              </ul>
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
