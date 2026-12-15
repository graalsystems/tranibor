// SPDX-License-Identifier: Apache-2.0
"use client";

import { Provenance } from "@/components/provenance";
import { Card, Empty, LEGENDE } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages, type MessageKey } from "@/lib/i18n";

export type RunAccess = {
  events: number;
  refusals: number;
  /** decisions whose kind was inferred from the title: the agent did not state `kind` */
  inferred?: number;
  tool_cost_eur?: number;
  access: {
    nature: string;
    target: string;
    requests: number;
    refusals: number;
    reasons?: string[];
  }[];
};

const LIBELLE: Record<string, MessageKey> = {
  read: "partsA.access.kind.read",
  write: "partsA.access.kind.write",
  execute: "partsA.access.kind.execute",
  network: "partsA.access.kind.network",
  tool: "partsA.access.kind.tool",
  other: "partsA.access.kind.other",
};

/**
 * What the agent touched.
 *
 * Everything was already logged — every permission, every refusal and its reason — but as a
 * raw ACP log: two agents produce two hundred events in a few minutes, and nobody reads them.
 * A log nobody reads is not an audit.
 *
 * Refusals come first, with their reason: that is what one comes looking for.
 */
export function Access({ acces }: { acces?: RunAccess }) {
  const rows = acces?.access ?? [];
  const refuses = rows.filter((l) => l.refusals > 0);
  const { t } = useMessages();
  const kindLabel = (nature: string) => {
    const key = LIBELLE[nature];
    return key ? t(key) : nature;
  };

  return (
    <Card
      title={t("partsA.access.title")}
      action={
        <span className="flex items-center gap-3 text-xs text-ink-muted">
          <Provenance de="observed" />
          {acces
            ? `${t("partsA.access.summary", { events: acces.events, refusals: acces.refusals })}${acces.inferred ? ` · ${t("partsA.access.inferred", { count: acces.inferred })}` : ""}`
            : "—"}
        </span>
      }
    >
      {rows.length === 0 ? (
        <Empty>{t("partsA.access.empty")}</Empty>
      ) : (
        <>
          {refuses.length > 0 && (
            <div className="mb-4 border-l-2 border-failed pl-3">
              <p className={cn(LEGENDE, "mb-1 text-failed-ink")}>
                {t("partsA.access.refused")}
              </p>
              <ul className="space-y-1 text-sm">
                {refuses.map((row) => (
                  <li key={`${row.nature}:${row.target}`}>
                    <span className="font-mono text-xs">{row.target}</span>
                    <span className="text-ink-muted">
                      {" "}
                      —{" "}
                      {row.reasons?.join(" · ") || t("partsA.access.noReason")}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>{t("partsA.access.kind")}</th>
                  <th>{t("partsA.access.target")}</th>
                  <th>{t("partsA.access.requests")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={`${row.nature}:${row.target}`}>
                    <td className="text-xs">{kindLabel(row.nature)}</td>
                    <td>
                      <span className="font-mono text-xs break-all">
                        {row.target}
                      </span>
                    </td>
                    <td className="text-xs">
                      {row.requests}
                      {row.refusals > 0 && (
                        <span className="text-danger-text">
                          {" "}
                          ·{" "}
                          {t("partsA.access.refusedCount", {
                            count: row.refusals,
                          })}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {acces?.tool_cost_eur ? (
            <p className="mt-2 text-xs text-ink-muted">
              {t("partsA.access.toolCost", {
                cost: acces.tool_cost_eur.toFixed(4),
              })}
            </p>
          ) : null}
        </>
      )}
    </Card>
  );
}
