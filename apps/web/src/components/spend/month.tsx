// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card, ReadState, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  type Currency,
  dailyBudgetSet,
  declaredRate,
  fxNote,
  money,
  monthForecast,
  monthStart,
  reportRate,
} from "@/lib/spend";
import { fetchReport, reportKey, type Scope } from "./breakdown";

/**
 * The current month, read once for the Spend page and the administration's overview: its report, its
 * forecast, and what can be said of its budget. When nobody set one (#2400), the cap that applies is the
 * projects' default: `budget` says so, and never multiplies it into a month.
 */
export function useMonth(scope: Scope, currency: Currency, now: Date) {
  const filtre = { since: monthStart(now) };
  const report = useQuery({
    queryKey: reportKey(scope, "day", filtre),
    queryFn: () => fetchReport(scope, "day", filtre),
  });
  const ceiling = useQuery({
    queryKey: ["policy-ceiling", scope.org],
    queryFn: () => api.policyCeiling(scope.org),
    retry: false,
  });
  if (!report.data) return { report, month: null };
  const forecast = monthForecast(
    report.data.rows,
    now,
    currency,
    report.data.total.budget_usd,
    currency === "USD" ? 1 : reportRate(report.data),
  );
  const dailyUsd = report.data.total.budget_usd ?? null;
  // A cap applies; whether a person chose it, the report says (`budget_set`, #2400: the organisation's
  // ceiling, or a policy a person published). From an API before that field, the organisation's ceiling
  // decides: until it is read (or when it cannot be), no month total and no share are shown.
  const setByAPerson = report.data.total.budget_set;
  const budget: Budget =
    forecast.budget === null || dailyUsd === null
      ? { kind: "none" }
      : typeof setByAPerson === "boolean"
        ? setByAPerson
          ? { kind: "set", month: forecast.budget }
          : { kind: "default", dailyUsd }
        : ceiling.data
        ? dailyBudgetSet(ceiling.data)
          ? { kind: "set", month: forecast.budget }
          : { kind: "default", dailyUsd }
        : { kind: ceiling.error ? "unknown" : "reading" };
  return { report, month: { data: report.data, forecast, budget } };
}

/**
 * Budget against actual for the current month, with a linear forecast to month end. The budget is
 * the daily budget the policy declares, times the month's days: say so, since it is not a monthly
 * figure anyone wrote down. When nobody set one (#2400), the cap that applies is the projects'
 * default: the card says so, and neither multiplies it into a month nor reads the spend against it.
 */
export function MonthPanel({
  scope,
  currency,
  now,
}: {
  scope: Scope;
  currency: Currency;
  now: Date;
}) {
  const { report, month } = useMonth(scope, currency, now);
  const { t } = useMessages();
  if (!month) {
    return (
      <Card title={t("shell.month.title")}>
        <ReadState lecture={report} quoi={t("shell.month.read")} />
      </Card>
    );
  }
  const { forecast, budget } = month;
  const declared = declaredRate(month.data);
  return (
    <Card title={t("shell.month.title")} eyebrow={t("shell.month.eyebrow")}>
      <div
        className="flex flex-wrap items-end gap-x-10 gap-y-3"
        data-testid="month"
      >
        <Stat
          value={money(forecast.spent, currency)}
          label={t("shell.month.spentIn", {
            elapsed: forecast.daysElapsed,
            days: forecast.daysInMonth,
          })}
        />
        <Stat
          value={money(forecast.forecast, currency)}
          label={t("shell.month.forecast")}
        />
        <BudgetStat budget={budget} currency={currency} />
        {budget.kind === "set" && forecast.budget !== null && (
          <Badge
            tone={forecast.over ? "danger" : "ok"}
            data-testid="budget-state"
          >
            {forecast.over
              ? t(
                  forecast.spent > forecast.budget
                    ? "shell.month.over"
                    : "shell.month.overByEnd",
                )
              : t("shell.month.share", {
                  percent: Math.round((forecast.ratio ?? 0) * 100),
                })}
          </Badge>
        )}
      </div>
      {budget.kind === "default" && (
        <p className="mt-3 text-xs text-ink-muted" data-testid="budget-default">
          {t(
            scope.project
              ? "shell.month.defaultProject"
              : "shell.month.defaultOrg",
            {
              cap: money(budget.dailyUsd, "USD"),
            },
          )}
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

/** What can be said of the budget: none, set by a person, the default cap, or not known yet. */
type Budget =
  | { kind: "none" }
  | { kind: "set"; month: number }
  | { kind: "default"; dailyUsd: number }
  | { kind: "reading" }
  | { kind: "unknown" };

function BudgetStat({
  budget,
  currency,
}: {
  budget: Budget;
  currency: Currency;
}) {
  const { t } = useMessages();
  switch (budget.kind) {
    case "set":
      return (
        <Stat
          value={money(budget.month, currency)}
          label={t("shell.month.budgetSet")}
        />
      );
    case "default":
      // Budgets are set and enforced in USD (ADR 0214): the cap is said as it applies.
      return (
        <Stat
          value={t("shell.month.noBudget")}
          label={t("shell.month.defaultCap", {
            cap: money(budget.dailyUsd, "USD"),
          })}
        />
      );
    case "reading":
      return <Stat value="…" label={t("shell.month.reading")} />;
    case "unknown":
      return <Stat value="—" label={t("shell.month.unknown")} />;
    case "none":
      return <Stat value="—" label={t("shell.month.noDailyBudget")} />;
  }
}
