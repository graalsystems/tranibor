// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Card, ReadState } from "@/components/ui";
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
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr>
                  {columns.map((key) => (
                    <th key={key} className="py-1 pr-4 font-medium">
                      {t(key)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {read.data.items.map((item) => (
                  <tr key={item.kind} data-testid={`retention-${item.kind}`} className="border-t border-line align-top">
                    <td className="py-1 pr-4">{t(KINDS[item.kind])}</td>
                    <td className="py-1 pr-4">{formatBytes(item.size_bytes ?? null)}</td>
                    <td className="py-1 pr-4">{item.rows ?? "—"}</td>
                    <td className="py-1 pr-4">{shortDate(item.oldest)}</td>
                    <td className="py-1 pr-4">
                      {item.days ? t("admin.retention.days", { days: item.days }) : t("admin.retention.forEver")}
                    </td>
                    <td className="py-1 pr-4">{lastPass(item.last_pass_at, item.last_deleted, !!item.last_failed)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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
