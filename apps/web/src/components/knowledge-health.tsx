// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A knowledge base's health (S88-03, S88-10, ADR 0246 §1): what the platform can prove is wrong, one line
 * per defect with the documents it counts. No score and no "good" colour: a line at zero is folded away,
 * a line above zero is shown as a fact to fix.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import type { KnowledgeBase, KnowledgeHealth, KnowledgeHealthLine } from "@/lib/types";

/** The eval's part of the report, in one sentence. */
export function evalLine(evaluation: KnowledgeHealth["eval"]): string {
  if (!evaluation.questions) return "No eval set: nothing measures whether questions find their documents.";
  const asked = `${evaluation.questions} question${evaluation.questions === 1 ? "" : "s"}`;
  if (!evaluation.ran_at) return `${asked}, never run.`;
  const pct = (value: number | null | undefined) => (value == null ? "—" : `${Math.round(value * 100)} %`);
  const scores = `recall@5 ${pct(evaluation.recall)}, first hit ${pct(evaluation.hit_at_1)}`;
  const outdated = evaluation.outdated ? " The documents changed since: run it again." : "";
  return `${asked}: ${scores}.${outdated}`;
}

function Line({ line }: { line: KnowledgeHealthLine }) {
  const [open, setOpen] = useState(false);
  const items = line.items ?? [];
  return (
    <li data-testid={`health-${line.key}`} className="rounded border border-line px-3 py-2">
      <button type="button" className="flex w-full items-baseline justify-between gap-3 text-left" onClick={() => setOpen(!open)}>
        <span>{line.label}</span>
        <span className="font-mono text-sm">{line.count}</span>
      </button>
      {open && (
        <ul className="mt-2 space-y-0.5 text-xs text-ink-muted">
          {items.map((item) => (
            <li key={item.id} className="font-mono">
              {item.name}
            </li>
          ))}
          {line.count > items.length && <li>… and {line.count - items.length} more</li>}
        </ul>
      )}
      {line.note && <p className="mt-1 text-xs text-ink-muted">{line.note}</p>}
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
  const health = useQuery({
    queryKey: ["knowledge-health", org, slug, base.updated_at, base.document_count],
    queryFn: () => api.getKnowledgeHealth(org, slug),
  });
  const lines = health.data?.lines ?? [];
  const found = lines.filter((line) => line.count > 0);
  const clean = lines.filter((line) => line.count === 0);
  return (
    <Card title="Health">
      <div className="space-y-3 text-sm" data-testid="knowledge-health">
        <p className="text-xs text-ink-muted">
          What the platform can prove about this base, read from its documents and sources with no model. There is no
          overall score, by design; each line is a fact to fix.
        </p>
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
              <p data-testid="health-clean">Nothing to fix among the {clean.length} checks.</p>
            )}
            {found.length > 0 && clean.length > 0 && (
              <p className="text-xs text-ink-muted">
                Clean: {clean.map((line) => line.label.toLowerCase()).join("; ")}.
              </p>
            )}
            <p className="text-xs" data-testid="health-eval">
              Eval: {evalLine(health.data.eval)}
            </p>
          </>
        )}
        {base.serving_mode === "files" && (
          <label className="flex items-start gap-2 border-t border-line pt-3 text-xs" title={canEdit ? undefined : why}>
            <input
              type="checkbox"
              aria-label="index this base"
              checked={Boolean(base.indexed)}
              disabled={!canEdit}
              onChange={(e) => onIndexed(e.target.checked)}
            />
            <span>
              Index this base for its eval and its audit. Runs are still served its files; every document is cut and
              embedded, which costs one embedding per passage, again at each change.
            </span>
          </label>
        )}
      </div>
    </Card>
  );
}
