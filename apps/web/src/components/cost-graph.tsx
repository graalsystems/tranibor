// SPDX-License-Identifier: Apache-2.0
"use client";

import { intlLocale, usd as usdBrut } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { amount, type Currency, money } from "@/lib/spend";
import type { CostReport } from "@/lib/types";

type CostRow = CostReport["rows"][number];

function dayLabel(key: string): string {
  const date = new Date(`${key}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return key;
  return new Intl.DateTimeFormat(intlLocale(), {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(date);
}

/**
 * The spend per day (S23-10). Before: fourteen bars with no date, no scale and no value, a
 * shape, not a measure; a bar's value could only be read on hover. Here the scale (the most expensive
 * day) on top, the first and last day below, and the table of values to unfold,
 * which is also what a screen reader reads.
 */
export function CostGraph({
  rows,
  currency,
}: {
  rows: CostRow[];
  currency?: Currency;
}) {
  const { t } = useMessages();
  // Dollars unless the page says otherwise: the project overview still reads the ledger in USD.
  const value = (row: CostRow) =>
    currency ? amount(row, currency) : row.cost_usd;
  const usd = (value: number) =>
    currency ? money(value, currency) : usdBrut(value);
  const max = Math.max(0, ...rows.map(value));
  const pic = rows.find((row) => value(row) === max);
  const premier = rows[0];
  const last = rows.at(-1);
  return (
    <div data-testid="cost-graph">
      <p className="mb-1 text-xs tabular-nums text-ink-muted" aria-hidden>
        {usd(max)}
      </p>
      <div
        className="flex h-40 items-end gap-1.5 border-t border-dashed border-t-line border-b border-b-ink"
        role="img"
        aria-label={
          pic
            ? t("partsA.costGraph.chartPeak", {
                count: rows.length,
                amount: usd(max),
                day: dayLabel(pic.key),
              })
            : t("partsA.costGraph.chart", { count: rows.length })
        }
      >
        {rows.map((row) => (
          <div
            key={row.key}
            title={t("partsA.costGraph.bar", {
              day: dayLabel(row.key),
              amount: usd(value(row)),
              runs: String(row.runs),
            })}
            style={{
              height: `${max > 0 ? Math.max(3, (value(row) / max) * 100) : 3}%`,
            }}
            className="flex-1 bg-agent transition-opacity hover:opacity-70"
          />
        ))}
      </div>
      {premier && last && (
        <p
          className="mt-1 flex justify-between text-xs text-ink-muted"
          aria-hidden
        >
          <span>{dayLabel(premier.key)}</span>
          <span>{dayLabel(last.key)}</span>
        </p>
      )}
      <details className="mt-2">
        <summary className="cursor-pointer text-xs text-ink-muted">
          {t("partsA.costGraph.asTable")}
        </summary>
        <div className="overflow-x-auto">
          <table aria-label={t("partsA.costGraph.table")}>
            <thead>
              <tr>
                <th>{t("partsA.costGraph.day")}</th>
                <th className="text-right">{t("partsA.costGraph.cost")}</th>
                <th className="text-right">{t("partsA.costGraph.runs")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td>{dayLabel(row.key)}</td>
                  <td className="text-right tabular-nums">{usd(value(row))}</td>
                  <td className="text-right tabular-nums">{row.runs}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
