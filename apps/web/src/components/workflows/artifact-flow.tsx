// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge, Card } from "@/components/ui";
import type { ArtifactFlow, ProcessStep } from "@/lib/types";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { inChangeRequest } from "@/lib/neutral-names";

/** What a hovered row lights up on the map: the boxes that produce the document, and those that read it. */
export type Highlight = Map<string, "produces" | "reads">;

export function highlightOf(flow: ArtifactFlow): Highlight {
  const lit: Highlight = new Map();
  for (const id of flow.read_by) lit.set(id, "reads");
  for (const id of flow.produced_by) lit.set(id, "produces");
  return lit;
}

const ORIGIN: Record<string, MessageKey> = {
  feedback: "workflow.artifacts.originFeedback",
  field: "workflow.artifacts.originField",
  attached: "workflow.artifacts.originAttached",
  missing: "workflow.artifacts.originMissing",
};

function Steps({
  ids,
  parId,
}: {
  ids: string[];
  parId: Map<string, ProcessStep>;
}) {
  if (ids.length === 0) return <span className="text-ink-muted">—</span>;
  return (
    <ul className="flex flex-wrap gap-1">
      {ids.map((id) => (
        <li key={id}>
          <Badge
            tone="neutral"
            variant="soft"
            dot={false}
            title={parId.get(id)?.to_display}
          >
            {id}
          </Badge>
        </li>
      ))}
    </ul>
  );
}

/**
 * The artifacts of a workflow, under its map (S39-13): who produces each document and who reads it.
 * The table is the source of truth — it reads on a screen reader and a phone; the highlight on the
 * map's boxes is decoration. Nothing against an API that predates `graph.artifacts`.
 */
export function ArtifactFlowCard({
  artifacts,
  steps,
  onHighlight,
}: {
  artifacts: ArtifactFlow[] | undefined;
  steps: ProcessStep[];
  onHighlight: (lit: Highlight | null) => void;
}) {
  const { t } = useMessages();
  if (!artifacts || artifacts.length === 0) return null;
  const parId = new Map(steps.map((s) => [s.id, s]));
  return (
    <Card
      title={t("workflow.artifacts.title")}
      data-testid="workflow-artifacts"
    >
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <caption className="sr-only">{t("workflow.artifacts.title")}</caption>
          <thead>
            <tr className="text-ink-muted">
              <th scope="col" className="py-1 pr-3 font-medium">
                {t("workflow.artifacts.artifact")}
              </th>
              <th scope="col" className="py-1 pr-3 font-medium">
                {t("workflow.artifacts.type")}
              </th>
              <th scope="col" className="py-1 pr-3 font-medium">
                {t("workflow.artifacts.producedBy")}
              </th>
              <th scope="col" className="py-1 font-medium">
                {t("workflow.artifacts.readBy")}
              </th>
            </tr>
          </thead>
          <tbody>
            {artifacts.map((a) => (
              <tr
                key={a.name}
                tabIndex={0}
                data-testid={`artifact-row-${a.name}`}
                className="border-t border-line align-top focus-visible:bg-surface-sunken hover:bg-surface-sunken"
                onMouseEnter={() => onHighlight(highlightOf(a))}
                onFocus={() => onHighlight(highlightOf(a))}
                onMouseLeave={() => onHighlight(null)}
                onBlur={() => onHighlight(null)}
              >
                <th scope="row" className="py-1.5 pr-3 font-normal">
                  <code className="text-ink">{a.name}</code>
                  <span className="mt-0.5 flex flex-wrap gap-1 text-ink-muted">
                    {a.context && (
                      <span>{t("workflow.artifacts.context")}</span>
                    )}
                    {inChangeRequest(a) && (
                      <span>{t("workflow.artifacts.inPullRequest")}</span>
                    )}
                  </span>
                </th>
                <td className="py-1.5 pr-3">
                  {a.type ?? (
                    <span className="text-ink-muted">
                      {t("workflow.artifacts.inline")}
                    </span>
                  )}
                </td>
                <td className="py-1.5 pr-3">
                  {a.produced_by.length > 0 ? (
                    <Steps ids={a.produced_by} parId={parId} />
                  ) : (
                    <span
                      className={
                        a.origin === "missing"
                          ? "text-retrying-ink"
                          : "text-ink-muted"
                      }
                    >
                      {ORIGIN[a.origin] ? t(ORIGIN[a.origin]!) : "—"}
                    </span>
                  )}
                  {a.origin === "feedback" && a.produced_by.length > 0 && (
                    <span className="mt-0.5 block text-ink-muted">
                      {t("workflow.artifacts.onRejection")}
                    </span>
                  )}
                </td>
                <td className="py-1.5">
                  <Steps ids={a.read_by} parId={parId} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
