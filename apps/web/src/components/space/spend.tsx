// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Wallet } from "lucide-react";
import { useState } from "react";
import { CostGraph } from "@/components/cost-graph";
import { Card, Empty, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { amount, type Currency, money, monthStart, orgCurrency } from "@/lib/spend";
import type { CostReport } from "@/lib/types";

export type SpendGroup = "day" | "automation" | "assistant";
const GROUPS: SpendGroup[] = ["day", "automation", "assistant"];

/** The key the API gives a line no automation started (a discussion's turn, a launch). */
export const NO_AUTOMATION = "—";

/**
 * What the person's space spent (`getMySpaceCosts`): this month by day, by what runs in their name, or by assistant.
 * A row whose discussion lines are all about one project says so ("about billing-api", ADR 0348 §11).
 */
export function SpaceSpend({ org }: { org: string }) {
  const { t } = useMessages();
  const { orgs } = useSession();
  const currency: Currency = orgCurrency(orgs, org);
  const [group, setGroup] = useState<SpendGroup>("day");
  const [since] = useState(() => monthStart(new Date()));
  const report = useQuery({
    queryKey: ["my-space-costs", org, group, since],
    queryFn: () => api.mySpaceCosts(org, group, { since }),
    enabled: !!org,
  });
  // The rows of `automation` are keyed by the automation's id: its title is read from the list.
  const automations = useQuery({
    queryKey: ["my-space-automations", org, "titles"],
    queryFn: () => api.mySpaceAutomations(org, { limit: 200 }),
    enabled: !!org && group === "automation",
  });
  const titles = new Map((automations.data?.items ?? []).map((row) => [row.id, row.title]));
  const label = (key: string) =>
    group === "automation"
      ? key === NO_AUTOMATION
        ? t("shell.space.spendNoAutomation")
        : (titles.get(key) ?? key)
      : key;

  return (
    <Card
      title={t("shell.space.spendTitle")}
      icon={Wallet}
      hue={7}
      action={
        <label className="flex items-center gap-2 text-xs text-ink-muted">
          <span>{t("shell.space.spendBy")}</span>
          <Select
            aria-label={t("shell.space.spendBy")}
            className="w-auto"
            value={group}
            onChange={(event) => setGroup(event.target.value as SpendGroup)}
          >
            {GROUPS.map((each) => (
              <option key={each} value={each}>
                {t(`shell.space.spendGroup.${each}`)}
              </option>
            ))}
          </Select>
        </label>
      }
    >
      {!report.data ? (
        <ReadState lecture={report} quoi={t("shell.space.spendReading")} />
      ) : (report.data.rows ?? []).length === 0 ? (
        <Empty icon={Wallet} hue={7}>
          {t("shell.space.spendNone")}
        </Empty>
      ) : (
        <div className="space-y-4">
          {group === "day" && <CostGraph rows={report.data.rows} currency={currency} />}
          {group !== "day" && <SpendRows rows={report.data.rows} currency={currency} label={label} />}
          <SpendTotal report={report.data} currency={currency} />
        </div>
      )}
    </Card>
  );
}

function SpendRows({
  rows,
  currency,
  label,
}: {
  rows: CostReport["rows"];
  currency: Currency;
  label: (key: string) => string;
}) {
  const { t } = useMessages();
  const ordered = [...rows].sort((a, b) => amount(b, currency) - amount(a, currency));
  return (
    <ul className="divide-y divide-line" data-testid="space-spend-rows">
      {ordered.map((row) => (
        <li key={row.key} className="flex flex-wrap items-baseline justify-between gap-3 py-2 text-sm">
          <span className="min-w-0">
            <span data-verbatim>{label(row.key)}</span>
            {row.subject_project && (
              <span className="ml-2 text-xs text-ink-muted" data-testid="spend-subject">
                {t("shell.space.about", { project: row.subject_project })}
              </span>
            )}
          </span>
          <span className="font-mono tabular-nums">{money(amount(row, currency), currency)}</span>
        </li>
      ))}
    </ul>
  );
}

function SpendTotal({ report, currency }: { report: CostReport; currency: Currency }) {
  const { t } = useMessages();
  const total = report.rows.reduce((sum, row) => sum + amount(row, currency), 0);
  const cap = report.total.budget_usd;
  return (
    <p className="text-sm" data-testid="space-spend-total">
      {cap === null || cap === undefined
        ? t("shell.space.spendTotal", { amount: money(total, currency) })
        : t("shell.space.spendTotalCap", { amount: money(total, currency), cap: usd(cap) })}
    </p>
  );
}
