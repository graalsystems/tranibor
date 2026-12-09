// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Badge, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { useMessages } from "@/lib/i18n";
import type { AskConnector } from "@/lib/types";

/** The reasons a connector's tools were left out, said once each. */
function distinct(connector: AskConnector): string[] {
  return [...new Set((connector.left_out ?? []).map((l) => l.reason))];
}

/**
 * The MCP servers Ask can use (S63-119, ADR 0277): every connector of the organisation, how Ask would read it
 * (as the person), how many of its read tools a discussion is offered and why the others are not, and the gesture
 * that opens it to Ask or closes it. A connector that cannot answer as a person says why and cannot be opened.
 */
export function AskSourcesAdmin({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const list = useQuery({
    queryKey: ["ask-connectors", org],
    queryFn: () => api.askConnectors(org),
  });
  if (list.error) return <ErrorNote>{t("admin.askSources.error")}</ErrorNote>;
  const rows = list.data?.items ?? [];
  const canChange = list.data?.can_change ?? false;

  async function run(
    selected: AskConnector[],
    gesture: (name: string) => Promise<unknown>,
  ) {
    setOutcome(
      await onEach(
        selected,
        (c) => c.name,
        (c) => gesture(c.name),
      ),
    );
    await client.invalidateQueries({ queryKey: ["ask-connectors", org] });
    await client.invalidateQueries({ queryKey: ["conversation-sources"] });
  }

  const bulkActions: BulkAction<AskConnector>[] = [
    {
      key: "open",
      label: t("admin.askSources.open"),
      run: (selected) =>
        run(selected, (name) => api.offerAskConnector(org, name)),
      disabled: (selected) =>
        !canChange || selected.some((c) => Boolean(c.not_offerable)),
    },
    {
      key: "close",
      label: t("admin.askSources.close"),
      run: (selected) =>
        run(selected, (name) => api.withdrawAskConnector(org, name)),
      disabled: () => !canChange,
    },
  ];

  const columns: DataColumn<AskConnector>[] = [
    {
      key: "name",
      header: t("admin.askSources.source"),
      cell: (c) => (
        <span className="flex flex-col">
          <span className="font-mono text-sm" data-verbatim>
            {c.name}
          </span>
          {c.description && (
            <span className="text-xs font-normal text-ink-muted" data-verbatim>
              {c.description}
            </span>
          )}
        </span>
      ),
      sortValue: (c) => c.name,
    },
    {
      key: "reads",
      header: t("admin.askSources.readsAs"),
      className: "text-xs",
      cell: (c) => (c.identity ? t(`ask.sourcesIdentity.${c.identity}`) : "—"),
      sortValue: (c) => c.identity ?? "",
    },
    {
      key: "availability",
      header: t("admin.askSources.availability"),
      className: "text-xs",
      cell: (c) =>
        c.availability === "all_projects" ||
        c.availability === "selected_projects"
          ? t(`admin.askSources.availabilityValue.${c.availability}`)
          : c.availability,
      sortValue: (c) => c.availability,
    },
    {
      key: "tools",
      header: t("admin.askSources.tools"),
      className: "text-xs",
      cell: (c) => (
        <span
          className="flex flex-col"
          data-testid={`ask-source-tools-${c.name}`}
        >
          <span>
            {t("admin.askSources.toolsOf", {
              n: c.offered_operations,
              m: c.read_operations,
            })}
          </span>
          {(c.left_out ?? []).length > 0 && (
            <span className="text-ink-muted">
              {t("admin.askSources.leftOut", {
                n: (c.left_out ?? []).length,
                reasons: distinct(c)
                  .map((reason) =>
                    t(`admin.askSources.leftOutReason.${reason as "over_cap"}`),
                  )
                  .join(", "),
              })}
            </span>
          )}
          {c.offered && c.read_operations === 0 && (
            <span className="text-ink-muted">
              {t("admin.askSources.noTools")}
            </span>
          )}
        </span>
      ),
      sortValue: (c) => c.offered_operations,
    },
    {
      key: "offered",
      header: t("admin.askSources.offered"),
      cell: (c) =>
        c.not_offerable ? (
          <span
            className="text-xs text-ink-muted"
            data-testid={`ask-source-reason-${c.name}`}
          >
            {t(`admin.askSources.notOfferable.${c.not_offerable}`)}
          </span>
        ) : (
          <Badge tone={c.offered ? "ok" : "neutral"}>
            {c.offered ? t("admin.askSources.yes") : t("admin.askSources.no")}
          </Badge>
        ),
      sortValue: (c) => (c.offered ? 1 : 0),
    },
    {
      key: "manage",
      header: "",
      cell: (c) => (
        <Link
          className="text-xs underline"
          href={`/connectors/installed/${encodeURIComponent(c.name)}`}
        >
          {t("admin.askSources.manage")}
        </Link>
      ),
    },
  ];

  return (
    <div className="space-y-3 text-sm" data-testid="ask-sources">
      <p>{t("admin.askSources.intro")}</p>
      {list.data && (
        <p className="text-ink-muted">
          {t("admin.askSources.limit", { n: list.data.tool_cap })}
        </p>
      )}
      {list.data && !list.data.ask_installation && (
        <p className="text-ink-muted">{t("admin.askSources.notInstalled")}</p>
      )}
      {list.data && !canChange && (
        <p className="text-ink-muted" data-testid="ask-sources-cannot-change">
          {t("admin.askSources.cannotChange")}
        </p>
      )}
      {outcome && (
        <BulkOutcomeNote outcome={outcome} testId="ask-sources-bulk-outcome" />
      )}
      {list.data && (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(c) => c.name}
          searchText={(c) => `${c.name} ${c.description ?? ""}`}
          searchPlaceholder={t("admin.askSources.search")}
          bulkActions={bulkActions}
          empty={t("admin.askSources.empty")}
          testId="ask-sources-table"
          rowTestId={(c) => `ask-source-${c.name}`}
        />
      )}
    </div>
  );
}
