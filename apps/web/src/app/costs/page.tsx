// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { CostGraph } from "@/components/cost-graph";
import {
  BreakdownCard,
  csvUrl,
  fetchReport,
  reportKey,
  type Scope,
} from "@/components/spend/breakdown";
import { DiscussionsAboutSpend } from "@/components/spend/discussions-about";
import { ToolCallsByDoorCard } from "@/components/spend/doors";
import { MonthPanel } from "@/components/spend/month";
import { Card, Empty, ErrorNote, ReadState, Select } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { CostReport } from "@/lib/types";
import {
  amount,
  type Currency,
  declaredRate,
  fxNote,
  type Measure,
  money,
  monthStart,
  orgCurrency,
  tokenCount,
  tokenTotals,
} from "@/lib/spend";

const PERIODES = [
  { id: "month", label: "shell.costs.thisMonth" },
  { id: "30", label: "shell.costs.last30" },
  { id: "90", label: "shell.costs.last90" },
] as const satisfies readonly { id: string; label: MessageKey }[];
type Periode = (typeof PERIODES)[number]["id"];

/** The first day of the period, `YYYY-MM-DD` (UTC, like the ledger's days). */
function depuis(periode: Periode, now: Date): string {
  if (periode === "month") return monthStart(now);
  return new Date(now.getTime() - Number(periode) * 86_400_000)
    .toISOString()
    .slice(0, 10);
}

/**
 * Where the money goes (S29-03): spend over time, this month against its budget with a forecast,
 * the agents, workflows, work items, runs and assistants that cost the most, models and tools apart, the tool calls by
 * the door they came through (S57-10), and the CSV of each breakdown. Each breakdown reads in money or
 * in tokens (input, output, cached; S64-07). The organisation by default;
 * `?project=<slug>` narrows it to one project.
 */
function Spend() {
  const { org, orgs } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const params = useSearchParams();
  const project = params.get("project");
  const scope: Scope = { org, project: project };
  const currency: Currency = orgCurrency(orgs, org);
  const [periode, setPeriode] = useState<Periode>("30");
  // The breakdowns in money or in tokens (S64-07): the same reports, another column read.
  const [measure, setMeasure] = useState<Measure>("cost");
  // Fixed once per mount: the forecast must not move under the reader's eyes.
  const [now] = useState(() => new Date());
  const filtre = { since: depuis(periode, now) };
  const byDay = useQuery({
    queryKey: reportKey(scope, "day", filtre),
    queryFn: () => fetchReport(scope, "day", filtre),
  });

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("shell.costs.title")}
          eyebrow={t("shell.costs.eyebrow")}
          description={t("shell.costs.description", { currency })}
        />
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.scope.label")}</span>
          <ProjectPicker
            org={org}
            aria-label={t("shell.scope.label")}
            emptyLabel={t("shell.scope.wholeOrg")}
            className="w-64"
            value={project ?? ""}
            onChange={(slug) =>
              router.replace(
                slug ? `/costs?project=${encodeURIComponent(slug)}` : "/costs",
              )
            }
          />
        </label>
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.costs.period")}</span>
          <Select
            aria-label={t("shell.costs.period")}
            className="w-auto"
            value={periode}
            onChange={(e) => setPeriode(e.target.value as Periode)}
          >
            {PERIODES.map((p) => (
              <option key={p.id} value={p.id}>
                {t(p.label)}
              </option>
            ))}
          </Select>
        </label>
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.costs.measure")}</span>
          <Select
            aria-label={t("shell.costs.measure")}
            className="w-auto"
            value={measure}
            onChange={(e) => setMeasure(e.target.value as Measure)}
          >
            <option value="cost">{t("shell.costs.cost")}</option>
            <option value="tokens">{t("shell.costs.tokens")}</option>
          </Select>
        </label>
      </div>

      <MonthPanel scope={scope} currency={currency} now={now} />

      <Card
        title={t("shell.costs.overTime")}
        action={
          <a
            href={csvUrl(scope, "day", filtre)}
            className="text-xs text-ink-muted hover:text-ink"
            download
          >
            CSV
          </a>
        }
      >
        {byDay.error ? (
          <ErrorNote>{String(byDay.error)}</ErrorNote>
        ) : !byDay.data ? (
          <ReadState lecture={byDay} quoi={t("shell.costs.readSpend")} />
        ) : byDay.data.rows.length === 0 ? (
          <Empty>{t("shell.costs.noSpend")}</Empty>
        ) : (
          <>
            <CostGraph rows={byDay.data.rows} currency={currency} />
            <p className="mt-3 text-sm" data-testid="period-total">
              {t("shell.costs.total", {
                amount: money(
                  byDay.data.rows.reduce((s, r) => s + amount(r, currency), 0),
                  currency,
                ),
              })}
            </p>
            <FxNote report={byDay.data} currency={currency} />
            <PeriodTokens total={byDay.data.total} />
          </>
        )}
        {/* Shown even when the project spent nothing itself: its discussions are paid by their people's spaces. */}
        <DiscussionsAboutSpend report={byDay.data} />
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topAgents")}
          group="agent"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topWorkflows")}
          group="workflow"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topWorkItems")}
          group="work_item"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topRuns")}
          group="run"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topAssistants")}
          group="assistant"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topPeople")}
          group="person"
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.topCodeSessions")}
          group="code_session"
          filtre={filtre}
        />
        {!project && (
          <BreakdownCard
            scope={scope}
            currency={currency}
            measure={measure}
            title={t("shell.costs.projects")}
            group="project"
            filtre={filtre}
          />
        )}
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.byModel")}
          group="model"
          filtre={{ ...filtre, kind: "model" }}
        />
        {/* A tool call reads and writes no model token: its card stays in money. */}
        <BreakdownCard
          scope={scope}
          currency={currency}
          title={t("shell.costs.byTool")}
          group="model"
          filtre={{ ...filtre, kind: "tool" }}
        />
        <ToolCallsByDoorCard
          scope={scope}
          currency={currency}
          filtre={filtre}
        />
        <BreakdownCard
          scope={scope}
          currency={currency}
          measure={measure}
          title={t("shell.costs.distillations")}
          group="model"
          filtre={{ ...filtre, kind: "distill" }}
        />
      </div>
    </div>
  );
}

/** Said wherever a figure was converted (ADR 0214): at which rate, set when, and that the USD is the ledger's. */
function FxNote({
  report,
  currency,
}: {
  report: CostReport;
  currency: Currency;
}) {
  const declared = declaredRate(report);
  if (!declared) return null;
  return (
    <p className="mt-1 text-xs text-ink-muted" data-testid="fx-note">
      {fxNote(currency, declared.rate, declared.setOn)}
    </p>
  );
}

/** The period's tokens, from the report's totals (ADR 0141 §1): the cached ones are part of the input. */
function PeriodTokens({ total }: { total: CostReport["total"] }) {
  const { t } = useMessages();
  const totals = tokenTotals(total);
  return (
    <p className="mt-1 text-sm text-ink-muted" data-testid="period-tokens">
      {t("shell.costs.periodTokens", {
        input: tokenCount(totals.input),
        cached: tokenCount(totals.cached),
        cacheWrite: tokenCount(totals.cacheWrite),
        output: tokenCount(totals.output),
      })}
    </p>
  );
}

export default function SpendPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("shell.costs.reading")}</Empty>}>
      <Spend />
    </Suspense>
  );
}
