// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Card,
  ReadState,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { formatBytes } from "@/lib/quantity";
import type { DataRetention } from "@/lib/types";

const KINDS: Record<DataRetention["items"][number]["kind"], MessageKey> = {
  run_detail: "admin.retention.kind.runDetail",
  events: "admin.retention.kind.events",
  webhook_deliveries: "admin.retention.kind.webhookDeliveries",
  received_events: "admin.retention.kind.receivedEvents",
  network_decisions: "admin.retention.kind.networkDecisions",
  assistant_reads: "admin.retention.kind.assistantReads",
};

/** What grows in the database and the rule that keeps it (ADR 0358). Read only: the rules are the deployment's. */
export default function DataRetentionPage() {
  const { t } = useMessages();
  const read = useQuery({ queryKey: ["data-retention"], queryFn: () => api.dataRetention() });
  const compaction = read.data?.compaction;
  const lastPass = (at: string | null | undefined, deleted: number | null | undefined, failed: boolean) =>
    at
      ? t(failed ? "admin.retention.failed" : "admin.retention.deleted", { at: shortDate(at), count: deleted ?? 0 })
      : t("admin.retention.never");
  const columns: MessageKey[] = [
    "admin.retention.what",
    "admin.retention.size",
    "admin.retention.rows",
    "admin.retention.oldest",
    "admin.retention.rule",
    "admin.retention.lastPass",
  ];
  return (
    <Card title={t("admin.retention.title")}>
      <p className="mb-3 text-xs text-ink-muted">{t("admin.retention.intro")}</p>
      <ReadState lecture={read} quoi={t("admin.retention.reading")} />
      {read.data && compaction && (
        <>
          <Table aria-label={t("admin.retention.title")}>
            <THead>
              <tr>
                {columns.map((key) => (
                  <TH key={key}>{t(key)}</TH>
                ))}
              </tr>
            </THead>
            <TBody>
              {read.data.items.map((item) => (
                <TR key={item.kind} data-testid={`retention-${item.kind}`}>
                  <TD>{t(KINDS[item.kind])}</TD>
                  <TD>{formatBytes(item.size_bytes ?? null)}</TD>
                  <TD>{item.rows ?? "—"}</TD>
                  <TD>{shortDate(item.oldest)}</TD>
                  <TD>
                    {item.days
                      ? t("admin.retention.days", { days: item.days })
                      : t("admin.retention.forEver")}
                  </TD>
                  <TD>
                    {lastPass(
                      item.last_pass_at,
                      item.last_deleted,
                      !!item.last_failed,
                    )}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <p className="mt-3 text-sm">
            {compaction.enabled
              ? t("admin.retention.compactionOn", { hours: compaction.after_hours })
              : t("admin.retention.compactionOff")}{" "}
            {compaction.enabled &&
              lastPass(compaction.last_pass_at, compaction.last_deleted, !!compaction.last_failed)}
          </p>
        </>
      )}
    </Card>
  );
}
