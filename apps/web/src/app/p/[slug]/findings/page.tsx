// SPDX-License-Identifier: Apache-2.0
"use client";

import { ImportedBadge } from "@/components/imported-badge";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Card, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { findingTypeLabel } from "@/lib/finding-type";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { FindingPage } from "@/lib/types";

type FindingDto = FindingPage["items"][number];

const SEVERITY_TONE: Record<string, string> = {
  critical: "text-danger-text font-semibold",
  high: "text-danger-text",
  medium: "text-warn",
  low: "text-ink-muted",
};

/** Severity sorts by weight, not alphabetically: critical above high above medium above low. */
const SEVERITY_RANK: Record<string, number> = {
  critical: 4,
  high: 3,
  medium: 2,
  low: 1,
};

const STATUS_LABEL: Record<string, MessageKey> = {
  pending: "project.findings.pending",
  created: "project.findings.created",
  duplicate: "project.findings.duplicate",
  dismissed: "project.findings.dismissed",
};

/** The findings of a project, every page of them: the table searches, sorts and pages what it holds (ADR 0265 §6). */
async function allFindings(
  slug: string,
  status: string,
): Promise<FindingDto[]> {
  const rows: FindingDto[] = [];
  let cursor: string | undefined;
  for (;;) {
    const params: Record<string, string> = { limit: "200" };
    if (status) params.status = status;
    if (cursor) params.cursor = cursor;
    const page = await api.findings(slug, params);
    rows.push(...page.items);
    if (!page.meta.has_more || !page.meta.next_cursor) return rows;
    cursor = page.meta.next_cursor;
  }
}

/**
 * A project's findings (rule A, ADR 0265): what its runs found, in the console's table — severity, type,
 * title, status, origin, evidence, when — searchable, sortable, in pages, with the status filter the API
 * answers. Triage acts on the ticked findings: create their tickets, make them agent-ready, mark them
 * duplicates or dismiss them, each confirmed first and each refusal named. A finding has no page of its
 * own, so a row opens nothing.
 */
export default function FindingsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const [status, setStatus] = useState<string>("");
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const findings = useQuery({
    queryKey: ["findings", slug, status],
    queryFn: () => allFindings(slug, status),
  });

  function triage(action: string) {
    return async (rows: FindingDto[]) => {
      setOutcome(null);
      const result = await onEach(
        rows,
        (finding) => finding.title,
        (finding) => api.findingAction(finding.id, action),
      );
      setOutcome(result);
      await queryClient.invalidateQueries({ queryKey: ["findings", slug] });
    };
  }
  const titles = (rows: FindingDto[]) => rows.map((f) => f.title).join(", ");

  const bulkActions: BulkAction<FindingDto>[] = [
    {
      key: "create_ticket",
      label: t("project.findings.bulkCreate"),
      run: triage("create_ticket"),
      disabled: (rows) => rows.some((f) => f.status !== "pending"),
      confirm: (rows) =>
        t("project.findings.createQuestion", {
          n: rows.length,
          titles: titles(rows),
        }),
    },
    {
      key: "agent_ready",
      label: t("project.findings.agentReady"),
      run: triage("agent_ready"),
      disabled: (rows) => rows.some((f) => f.status !== "created"),
      confirm: (rows) =>
        t("project.findings.agentReadyQuestion", {
          n: rows.length,
          titles: titles(rows),
        }),
    },
    {
      key: "mark_duplicate",
      label: t("project.findings.duplicate"),
      run: triage("mark_duplicate"),
      disabled: (rows) => rows.some((f) => f.status === "duplicate"),
      confirm: (rows) =>
        t("project.findings.duplicateQuestion", {
          n: rows.length,
          titles: titles(rows),
        }),
    },
    {
      key: "dismiss",
      label: t("project.findings.dismiss"),
      tone: "danger",
      run: triage("dismiss"),
      disabled: (rows) => rows.some((f) => f.status === "dismissed"),
      confirm: (rows) =>
        t("project.findings.dismissQuestion", {
          n: rows.length,
          titles: titles(rows),
        }),
    },
  ];

  // A finding names its work items by their tracker key (`acme/app#12`), which is not a console address.
  const item = (key: string) => (
    <span className="font-mono text-xs" data-verbatim>
      {key}
    </span>
  );
  const columns: DataColumn<FindingDto>[] = [
    {
      key: "title",
      header: t("project.findings.titleColumn"),
      cell: (finding) => (
        <span>
          {finding.title}
          <ImportedBadge imported={finding.imported} className="ml-2" />
          {(finding.occurrences ?? 1) > 1 && (
            <span className="ml-2 rounded bg-surface-muted px-1 text-xs">
              ×{finding.occurrences}
            </span>
          )}
        </span>
      ),
      sortValue: (finding) => finding.title,
    },
    {
      key: "severity",
      header: t("project.findings.severity"),
      cell: (finding) => (
        <span className={SEVERITY_TONE[finding.severity] ?? ""}>
          {finding.severity}
        </span>
      ),
      sortValue: (finding) => SEVERITY_RANK[finding.severity] ?? 0,
    },
    {
      key: "type",
      header: t("project.findings.type"),
      cell: (finding) => (
        <span title={finding.type_title ? finding.type : undefined}>
          {findingTypeLabel(finding)}
        </span>
      ),
      sortValue: (finding) => findingTypeLabel(finding),
    },
    {
      key: "status",
      header: t("project.findings.status"),
      cell: (finding) => (
        <span className="whitespace-nowrap">
          {STATUS_LABEL[finding.status]
            ? t(STATUS_LABEL[finding.status]!)
            : finding.status}
          {finding.created_work_item_key && (
            <span className="ml-1 text-ink-muted">
              → {item(finding.created_work_item_key)}
            </span>
          )}
        </span>
      ),
      sortValue: (finding) => finding.status,
    },
    {
      key: "origin",
      header: t("project.findings.origin"),
      cell: (finding) =>
        finding.origin_work_item_key ? (
          item(finding.origin_work_item_key)
        ) : (
          <span className="text-ink-muted">—</span>
        ),
      sortValue: (finding) => finding.origin_work_item_key,
    },
    {
      key: "evidence",
      header: t("project.findings.evidence"),
      cell: (finding) => (
        <span
          className="block max-w-72 truncate font-mono text-xs text-ink-muted"
          title={finding.evidence}
        >
          {finding.evidence}
        </span>
      ),
    },
    {
      key: "found",
      header: t("project.findings.found"),
      cell: (finding) => (
        <span
          className="text-xs whitespace-nowrap"
          title={shortDate(finding.created_at)}
        >
          {relative(finding.created_at)}
        </span>
      ),
      sortValue: (finding) => finding.created_at,
    },
  ];

  return (
    <Card title={t("project.findings.title")}>
      {!findings.data ? (
        <ReadState lecture={findings} quoi={t("project.findings.read")} />
      ) : (
        <div className="space-y-3" data-testid="findings">
          {outcome && (
            <BulkOutcomeNote outcome={outcome} testId="findings-outcome" />
          )}
          <DataTable
            rows={findings.data}
            columns={columns}
            rowKey={(finding) => finding.id}
            searchText={(finding) =>
              [
                finding.title,
                finding.type,
                finding.type_title ?? "",
                finding.severity,
                finding.status,
                finding.evidence,
                finding.origin_work_item_key ?? "",
                finding.created_work_item_key ?? "",
              ].join(" ")
            }
            searchPlaceholder={t("project.findings.search")}
            bulkActions={bulkActions}
            caption={t("project.findings.title")}
            empty={t("project.findings.none")}
            initialSort={{ key: "found", direction: "desc" }}
            toolbar={
              <label className="flex items-center gap-2">
                <span className="text-xs text-ink-muted">
                  {t("project.findings.filter")}
                </span>
                <Select
                  value={status}
                  onChange={(event) => setStatus(event.target.value)}
                  className="w-auto"
                >
                  <option value="">{t("project.findings.all")}</option>
                  <option value="pending">
                    {t("project.findings.pending")}
                  </option>
                  <option value="created">
                    {t("project.findings.created")}
                  </option>
                  <option value="duplicate">
                    {t("project.findings.duplicates")}
                  </option>
                  <option value="dismissed">
                    {t("project.findings.dismissed")}
                  </option>
                  <option value="held">{t("project.findings.held")}</option>
                </Select>
              </label>
            }
          />
        </div>
      )}
    </Card>
  );
}
