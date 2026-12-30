// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * What a customer uses and costs (S112-47): this month and the six before it, as figures with a bar each, the
 * CSV of a month to write invoices from, and who stopped opening the app. A month the server does not give is
 * not drawn: it is unknown, not zero.
 */
import { useState } from "react";
import type { AppInstallation, AppUsage } from "@tranibor/contracts/api";
import { Badge, Button, Card, ErrorNote, Input } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { intlLocale, relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { monthName } from "@/lib/usage";
import { said } from "./common";

const QUIET_MS = 14 * 24 * 3600 * 1000;
const OPENERS = ["person", "phone", "mail", "schedule", "other"] as const;

function money(cost: string, currency: string): string {
  return new Intl.NumberFormat(intlLocale(), { style: "currency", currency }).format(Number(cost));
}

/** Nobody of this customer opened the app for 14 days, or ever since it was made that long ago. */
export function Quiet({ installation }: { installation: AppInstallation }) {
  const { t } = useMessages();
  const [now] = useState(() => Date.now());
  const since = Date.parse(installation.last_seen_at ?? installation.created_at);
  if (installation.status === "suspended" || !(now - since > QUIET_MS)) return null;
  return (
    <Badge tone="warn" className="ml-2">
      {t("appsAdmin.usage.quiet")}
    </Badge>
  );
}

/** The list's cell: who came and what it cost, this month so far. */
export function ThisMonth({ usage }: { usage: AppUsage | undefined }) {
  const { t } = useMessages();
  if (!usage) return <>{t("appsAdmin.none")}</>;
  return (
    <span className="whitespace-nowrap">
      {t("appsAdmin.usage.people", { n: usage.people })}
      <span className="block text-xs text-ink-muted">{money(usage.cost, usage.currency)}</span>
    </span>
  );
}

export function UsageCard({ installation }: { installation: AppInstallation }) {
  const { t } = useMessages();
  const current = installation.usage;
  if (!current) return null;
  const months = [...(installation.usage_history ?? []), current];
  const most = Math.max(...months.map((m) => Number(m.cost)), 0);
  const figures = [
    [t("appsAdmin.usage.came"), String(current.people)],
    [t("appsAdmin.usage.decisions"), String(current.decisions)],
    [t("appsAdmin.usage.workItems"), String(current.work_items)],
    [t("appsAdmin.usage.cost"), money(current.cost, current.currency)],
    [t("appsAdmin.usage.minutes"), String(current.run_minutes)],
    [t("appsAdmin.usage.messages"), String(current.phone_messages)],
  ] as const;
  const opened = OPENERS.filter((by) => current.work_items_by?.[by]);
  return (
    <Card data-testid="apps-usage" title={t("appsAdmin.usage.title")}>
      <div className="space-y-3 text-sm">
        <p className="text-ink-muted">
          {t("appsAdmin.usage.soFar", { month: monthName(current.month), when: relative(current.as_of) })}
        </p>
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {figures.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className="text-lg font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        {opened.length > 0 && (
          <p>
            {t("appsAdmin.usage.openedBy")}{" "}
            {opened.map((by) => `${t(`appsAdmin.usage.by.${by}`)} ${current.work_items_by?.[by]}`).join(", ")}
          </p>
        )}
        {months.length > 1 && (
          <table className="w-full text-xs">
            <caption className="text-left font-medium">{t("appsAdmin.usage.byMonth")}</caption>
            <thead>
              <tr className="text-ink-muted">
                <th className="text-left font-normal">{t("appsAdmin.usage.month")}</th>
                <th aria-hidden />
                <th className="text-right font-normal">{t("appsAdmin.usage.cost")}</th>
                <th className="text-right font-normal">{t("appsAdmin.usage.came")}</th>
              </tr>
            </thead>
            <tbody>
              {months.map((m) => (
                <tr key={m.month}>
                  <th scope="row" className="pr-2 text-left font-normal whitespace-nowrap">
                    {monthName(m.month)}
                  </th>
                  <td aria-hidden className="w-full">
                    <div
                      className="h-2 rounded-sm bg-primary"
                      style={{ width: `${most ? (100 * Number(m.cost)) / most : 0}%` }}
                    />
                  </td>
                  <td className="pl-2 text-right whitespace-nowrap">{money(m.cost, m.currency)}</td>
                  <td className="pl-3 text-right">{m.people}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Card>
  );
}

/** `YYYY-MM` of the UTC month `back` months ago. */
function monthAgo(back: number): string {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - back, 1)).toISOString().slice(0, 7);
}

/** The CSV of a month, one line per customer: the last finished month is the one invoices are written for. */
export function UsageDownload({ org }: { org: string }) {
  const { t } = useMessages();
  const [month, setMonth] = useState(() => monthAgo(1));
  const [error, setError] = useState<string | null>(null);

  async function download() {
    setError(null);
    try {
      const url = URL.createObjectURL(await orgAppApi.usage(org, month));
      const link = document.createElement("a");
      link.href = url;
      link.download = `apps-${org}-${month}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-end gap-2" data-testid="apps-usage-download">
      <Input
        type="month"
        className="w-44"
        aria-label={t("appsAdmin.usage.monthOfCsv")}
        value={month}
        max={monthAgo(0)}
        onChange={(event) => setMonth(event.target.value)}
      />
      <Button size="sm" disabled={!month} onClick={() => void download()}>
        {t("appsAdmin.usage.download")}
      </Button>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
