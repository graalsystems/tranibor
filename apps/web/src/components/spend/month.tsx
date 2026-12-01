// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card, ReadState, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { type Currency, dailyBudgetSet, declaredRate, fxNote, money, monthForecast, monthStart, reportRate } from "@/lib/spend";
import { fetchReport, reportKey, type Scope } from "./breakdown";

/**
 * Budget against actual for the current month, with a linear forecast to month end. The budget is
 * the daily budget the policy declares, times the month's days: say so, since it is not a monthly
 * figure anyone wrote down. When nobody set one (#2400), the cap that applies is the projects'
 * default: the card says so, and neither multiplies it into a month nor reads the spend against it.
 */
export function MonthPanel({ scope, currency, now }: { scope: Scope; currency: Currency; now: Date }) {
  const filtre = { since: monthStart(now) };
  const report = useQuery({ queryKey: reportKey(scope, "day", filtre), queryFn: () => fetchReport(scope, "day", filtre) });
  const ceiling = useQuery({ queryKey: ["policy-ceiling", scope.org], queryFn: () => api.policyCeiling(scope.org), retry: false });
  if (!report.data) {
    return (
      <Card title="This month">
        <ReadState lecture={report} quoi="this month's spend" />
      </Card>
    );
  }
  const forecast = monthForecast(report.data.rows, now, currency, report.data.total.budget_usd, currency === "USD" ? 1 : reportRate(report.data));
  const declared = declaredRate(report.data);
  const dailyUsd = report.data.total.budget_usd ?? null;
  // A cap applies, but whether a person chose it is read from the organisation's ceiling: until it is
  // read (or when it cannot be), no month total and no share are shown.
  const budget: Budget =
    forecast.budget === null || dailyUsd === null
      ? { kind: "none" }
      : ceiling.data
        ? dailyBudgetSet(ceiling.data)
          ? { kind: "set", month: forecast.budget }
          : { kind: "default", dailyUsd }
        : { kind: ceiling.error ? "unknown" : "reading" };
  return (
    <Card title="This month" eyebrow="Budget against actual">
      <div className="flex flex-wrap items-end gap-x-10 gap-y-3" data-testid="month">
        <Stat value={money(forecast.spent, currency)} label={`Spent in ${forecast.daysElapsed} of ${forecast.daysInMonth} days`} />
        <Stat value={money(forecast.forecast, currency)} label="Forecast at month end (linear)" />
        <BudgetStat budget={budget} currency={currency} />
        {budget.kind === "set" && forecast.budget !== null && (
          <Badge tone={forecast.over ? "danger" : "ok"} data-testid="budget-state">
            {forecast.over
              ? `Over budget${forecast.spent > forecast.budget ? "" : " by month end"}`
              : `${Math.round((forecast.ratio ?? 0) * 100)} % of the budget spent`}
          </Badge>
        )}
      </div>
      {budget.kind === "default" && (
        <p className="mt-3 text-xs text-ink-muted" data-testid="budget-default">
          Nobody set a daily budget for the organisation. What bounds the spend is the daily cap of{" "}
          {scope.project ? "the project's policy" : "each project's policy"} ({money(budget.dailyUsd, "USD")} a day
          {scope.project ? "" : " in all"}), as its template or the platform&apos;s preset wrote it unless someone
          edited the policy. An administrator sets a budget in the organisation&apos;s policy ceiling (Administration,
          &ldquo;Daily spend per project&rdquo;).
        </p>
      )}
      {declared && (
        <p className="mt-3 text-xs text-ink-muted" data-testid="fx-note">
          {fxNote(currency, declared.rate, declared.setOn)}
        </p>
      )}
    </Card>
  );
}

/** What the card can say of the budget: none, set by a person, the default cap, or not known yet. */
type Budget =
  | { kind: "none" }
  | { kind: "set"; month: number }
  | { kind: "default"; dailyUsd: number }
  | { kind: "reading" }
  | { kind: "unknown" };

function BudgetStat({ budget, currency }: { budget: Budget; currency: Currency }) {
  switch (budget.kind) {
    case "set":
      return <Stat value={money(budget.month, currency)} label="Budget: daily budget × days in the month" />;
    case "default":
      // Budgets are set and enforced in USD (ADR 0214): the cap is said as it applies.
      return <Stat value="No budget set" label={`The default cap of ${money(budget.dailyUsd, "USD")} a day applies`} />;
    case "reading":
      return <Stat value="…" label="Reading whether a budget was set" />;
    case "unknown":
      return <Stat value="—" label="Whether a budget was set could not be read" />;
    case "none":
      return <Stat value="—" label="No daily budget set" />;
  }
}
