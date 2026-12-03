// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Coins } from "lucide-react";
import { useState } from "react";
import { Card, Empty, ReadState, Stat, buttonClasses } from "@/components/ui";
import type { CostFilter } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import {
  amount,
  type Currency,
  type Measure,
  money,
  tokenCount,
  tokenTotals,
} from "@/lib/spend";
import {
  BreakdownTable,
  csvUrl,
  fetchReport,
  reportKey,
  type Scope,
} from "./breakdown";

/** The groupings a tokens-and-cost panel may offer, as the cost report names them (ADR 0141 §1). */
export type PanelGroup =
  | "model"
  | "stage"
  | "agent"
  | "workflow"
  | "run"
  | "assistant";

const GROUP_LABELS: Record<PanelGroup, MessageKey> = {
  model: "shell.tokens.byModel",
  stage: "shell.tokens.byStage",
  agent: "shell.tokens.byAgent",
  workflow: "shell.tokens.byWorkflow",
  run: "shell.tokens.byRun",
  assistant: "shell.tokens.byAssistant",
};

const MEASURES: Array<{ id: Measure; label: MessageKey }> = [
  { id: "cost", label: "shell.tokens.cost" },
  { id: "tokens", label: "shell.tokens.tokens" },
];

/**
 * Tokens and cost (S64-07, ADR 0141 §1): the same cost report every spend screen reads, narrowed to
 * what the page is about — a project, one of its workflows, an agent, an assistant (S64-09d) — over the
 * last `days` days.
 * Its totals say the input, output and cached tokens next to the money; one grouping at a time,
 * in money or in tokens; the CSV is exactly the grouping and the filter shown. The money is in
 * dollars by default, as on every project, work item and agent screen (S23-10: the currency of
 * everything an agent spends); only the organisation's Spend page reads its own currency.
 */
export function TokensAndCostPanel({
  project = null,
  filter = {},
  groups,
  days = 30,
  currency = "USD",
}: {
  /** A project's slug, or `null` for the organisation's report. */
  project?: string | null;
  /** The page's own filter: `{ workflow }`, `{ agent }`, `{ assistant }` (an installation id), nothing for a project. */
  filter?: Pick<CostFilter, "agent" | "workflow" | "work_item" | "assistant">;
  groups: PanelGroup[];
  days?: number;
  currency?: Currency;
}) {
  const { org } = useSession();
  const { t } = useMessages();
  const scope: Scope = { org, project };
  // Fixed once per mount: the period does not slide under the reader's eyes.
  const [since] = useState(() =>
    new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10),
  );
  const [group, setGroup] = useState<PanelGroup>(groups[0] ?? "model");
  const [measure, setMeasure] = useState<Measure>("cost");
  const filtre: CostFilter = { since, ...filter };
  const report = useQuery({
    queryKey: reportKey(scope, group, filtre),
    queryFn: () => fetchReport(scope, group, filtre),
  });
  const totals = tokenTotals(report.data?.total);
  const cost = report.data ? amount(report.data.total, currency) : undefined;
  return (
    <Card
      eyebrow={t("shell.tokens.lastDays", { days })}
      title={t("shell.tokens.title")}
      icon={Coins}
      hue={7}
      data-testid="tokens-and-cost"
      action={
        <a
          href={csvUrl(scope, group, filtre)}
          className="text-xs text-ink-muted hover:text-ink"
          download
        >
          CSV
        </a>
      }
    >
      {!report.data ? (
        <ReadState lecture={report} quoi={t("shell.tokens.read")} />
      ) : (
        <div className="space-y-4">
          <div
            className="flex flex-wrap gap-x-10 gap-y-3"
            data-testid="token-totals"
          >
            <Stat
              value={
                <span data-testid="total-input">
                  {tokenCount(totals.input)}
                </span>
              }
              label={t("shell.tokens.input")}
            />
            <Stat
              value={
                <span data-testid="total-output">
                  {tokenCount(totals.output)}
                </span>
              }
              label={t("shell.tokens.output")}
            />
            <Stat
              value={
                <span data-testid="total-cached">
                  {tokenCount(totals.cached)}
                </span>
              }
              label={t("shell.tokens.cached")}
              hint={t("shell.tokens.cachedHint")}
            />
            <Stat
              value={
                <span data-testid="total-cache-write">
                  {tokenCount(totals.cacheWrite)}
                </span>
              }
              label={t("shell.tokens.cacheWrite")}
              hint={t("shell.tokens.cacheWriteHint")}
            />
            <Stat
              value={
                <span data-testid="total-cost">
                  {money(cost ?? 0, currency)}
                </span>
              }
              label={t("shell.tokens.cost")}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div
              role="group"
              aria-label={t("shell.tokens.groupBy")}
              className="flex flex-wrap gap-1"
            >
              {groups.map((g) => (
                <button
                  key={g}
                  type="button"
                  aria-pressed={group === g}
                  onClick={() => setGroup(g)}
                  className={buttonClasses(
                    group === g ? "primary" : "ghost",
                    "sm",
                  )}
                >
                  {t(GROUP_LABELS[g])}
                </button>
              ))}
            </div>
            <div
              role="group"
              aria-label={t("shell.tokens.measure")}
              className="flex gap-1"
            >
              {MEASURES.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={measure === m.id}
                  onClick={() => setMeasure(m.id)}
                  className={buttonClasses(
                    measure === m.id ? "primary" : "ghost",
                    "sm",
                  )}
                >
                  {t(m.label)}
                </button>
              ))}
            </div>
          </div>
          {report.data.rows.length === 0 ? (
            <Empty>{t("shell.spend.nothingSpent")}</Empty>
          ) : (
            <BreakdownTable
              rows={report.data.rows}
              currency={currency}
              measure={measure}
              label={t("shell.tokens.tableLabel", {
                group: t(GROUP_LABELS[group]).toLowerCase(),
              })}
              testId={`panel-${group}`}
              n={8}
            />
          )}
        </div>
      )}
    </Card>
  );
}
