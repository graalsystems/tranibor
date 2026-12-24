// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Badge, Select } from "@/components/ui";
import { DataTable, type DataColumn } from "@/components/data-table";
import { CLASSES } from "@/lib/data-policy";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { CLASS_LABEL } from "@/lib/library-model-words";
import type { DataClass, DataPolicyReportRow } from "@/lib/types";

const VERDICTS = ["allowed", "would_refuse", "refused"] as const;
const VERDICT_LABEL: Record<(typeof VERDICTS)[number], MessageKey> = {
  allowed: "partsB.dataClasses.report.verdict.allowed",
  would_refuse: "partsB.dataClasses.report.verdict.wouldRefuse",
  refused: "partsB.dataClasses.report.verdict.refused",
};
const VERDICT_TONE = { allowed: "ok", would_refuse: "warn", refused: "danger" } as const;
const KIND_LABEL: Record<DataPolicyReportRow["subject_kind"], MessageKey> = {
  project: "partsB.dataClasses.report.kind.project",
  agent: "partsB.dataClasses.report.kind.agent",
  usage: "partsB.dataClasses.report.kind.usage",
};

/** The filters of the report, kept in the address: each is empty when it does not narrow. */
export function reportFiltersOf(query: URLSearchParams): { verdict: string; dataClass: string } {
  const verdict = query.get("verdict") ?? "";
  const dataClass = query.get("class") ?? "";
  return {
    verdict: (VERDICTS as readonly string[]).includes(verdict) ? verdict : "",
    dataClass: (CLASSES as readonly string[]).includes(dataClass) ? dataClass : "",
  };
}

export function reportHref(filters: { verdict?: string; dataClass?: string }): string {
  const params = new URLSearchParams();
  if (filters.verdict) params.set("verdict", filters.verdict);
  if (filters.dataClass) params.set("class", filters.dataClass);
  const text = params.toString();
  return text ? `/admin/data-classes?${text}` : "/admin/data-classes";
}

/** What the policy does, or would do, for each project and platform use: one row per subject and model. */
export function DataPolicyReport({ rows }: { rows: readonly DataPolicyReportRow[] }) {
  const { t } = useMessages();
  const router = useRouter();
  const filters = reportFiltersOf(useSearchParams());
  const show = (next: Partial<typeof filters>) => router.replace(reportHref({ ...filters, ...next }), { scroll: false });
  const shown = rows.filter(
    (row) => (!filters.verdict || row.verdict === filters.verdict) && (!filters.dataClass || row.data_class === filters.dataClass),
  );
  const verdictBadge = (verdict: string) => {
    const known = (VERDICTS as readonly string[]).includes(verdict);
    return (
      <Badge tone={known ? VERDICT_TONE[verdict as keyof typeof VERDICT_TONE] : "neutral"}>
        {known ? t(VERDICT_LABEL[verdict as keyof typeof VERDICT_LABEL]) : t("partsB.dataClasses.report.verdict.unassessed")}
      </Badge>
    );
  };
  const columns: DataColumn<DataPolicyReportRow>[] = [
    {
      key: "subject",
      header: t("partsB.dataClasses.report.col.subject"),
      cell: (row) => (
        <span className="block">
          <span data-verbatim>{row.subject}</span>{" "}
          <span className="text-xs text-ink-muted">
            {t(KIND_LABEL[row.subject_kind])}
            {row.project && row.subject_kind === "agent" ? ` · ${row.project}` : ""}
          </span>
        </span>
      ),
      sortValue: (row) => row.subject,
    },
    {
      key: "class",
      header: t("partsB.dataClasses.report.col.class"),
      cell: (row) => <Badge tone="neutral">{t(CLASS_LABEL[row.data_class as DataClass])}</Badge>,
      sortValue: (row) => CLASSES.indexOf(row.data_class),
    },
    {
      key: "raisedBy",
      header: t("partsB.dataClasses.report.col.raisedBy"),
      cell: (row) => (
        <span className="text-xs">
          {row.raised_by
            ? t("partsB.dataClasses.report.raisedBy", { source: row.raised_by })
            : t("partsB.dataClasses.report.raisedByDefault")}
        </span>
      ),
      sortValue: (row) => row.raised_by ?? "",
    },
    {
      key: "model",
      header: t("partsB.dataClasses.report.col.model"),
      cell: (row) => <span data-verbatim>{row.model}</span>,
      sortValue: (row) => row.model ?? "",
    },
    {
      key: "verdict",
      header: t("partsB.dataClasses.report.col.verdict"),
      cell: (row) => verdictBadge(row.verdict),
      sortValue: (row) => row.verdict,
    },
    {
      key: "message",
      header: t("partsB.dataClasses.report.col.message"),
      cell: (row) => <span className="text-xs text-ink-muted">{row.message}</span>,
    },
  ];
  return (
    <DataTable
      testId="data-policy-report"
      rows={shown}
      columns={columns}
      rowKey={(row) => `${row.subject_kind}|${row.project ?? ""}|${row.subject}|${row.model}`}
      searchText={(row) => `${row.subject} ${row.model ?? ""} ${row.raised_by ?? ""} ${row.message}`}
      searchPlaceholder={t("partsB.dataClasses.report.search")}
      empty={t("partsB.dataClasses.report.empty")}
      toolbar={
        <div className="flex flex-wrap gap-2">
          <Select
            aria-label={t("partsB.dataClasses.report.filter.verdict")}
            value={filters.verdict}
            onChange={(event) => show({ verdict: event.target.value })}
          >
            <option value="">{t("partsB.dataClasses.report.filter.verdictAll")}</option>
            {VERDICTS.map((v) => (
              <option key={v} value={v}>
                {t(VERDICT_LABEL[v])}
              </option>
            ))}
          </Select>
          <Select
            aria-label={t("partsB.dataClasses.report.filter.class")}
            value={filters.dataClass}
            onChange={(event) => show({ dataClass: event.target.value })}
          >
            <option value="">{t("partsB.dataClasses.report.filter.classAll")}</option>
            {CLASSES.map((c) => (
              <option key={c} value={c}>
                {t(CLASS_LABEL[c])}
              </option>
            ))}
          </Select>
        </div>
      }
    />
  );
}
