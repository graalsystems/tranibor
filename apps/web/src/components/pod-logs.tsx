// SPDX-License-Identifier: Apache-2.0
/**
 * The runner pod's log tail and how the pod ended (S36-02, S36-03). What the ACP journal cannot
 * say: a pod that died before the agent spoke — an image that does not pull, a CLI that crashes,
 * an OOM kill. Lines arrive redacted from the API; the console shows them as they are.
 */
"use client";

import { Badge, Empty, LEGENDE } from "@/components/ui";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { RunLogs } from "@/lib/types";

export function PodLogs({ logs }: { logs: RunLogs | undefined }) {
  const { t } = useMessages();
  if (!logs) return <Empty>{t("partsB.podLogs.loading")}</Empty>;
  if (logs.source === "none") {
    return <Empty>{t("partsB.podLogs.none")}</Empty>;
  }
  const lines = logs.lines ?? [];
  const ended = logs.source === "archive";
  return (
    <div className="space-y-3" data-testid="pod-logs" data-source={logs.source}>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge
          tone={ended ? "neutral" : "running"}
          data-testid="pod-logs-source"
        >
          {ended ? t("partsB.podLogs.archived") : t("partsB.podLogs.live")}
        </Badge>
        <span className="font-mono text-ink-muted">
          {t("partsB.podLogs.state", { state: logs.state })}
        </span>
        {logs.exit_code !== null && logs.exit_code !== undefined && (
          <span
            className="font-mono text-ink-muted"
            data-testid="pod-exit-code"
          >
            {t("partsB.podLogs.exit", { code: logs.exit_code })}
          </span>
        )}
        {logs.reason && (
          <Badge
            tone={logs.state === "failed" ? "danger" : "neutral"}
            data-testid="pod-reason"
          >
            {logs.reason}
          </Badge>
        )}
        {logs.captured_at && (
          <span className="text-ink-muted">
            {t(
              ended ? "partsB.podLogs.archivedAt" : "partsB.podLogs.capturedAt",
              { when: shortDate(logs.captured_at) },
            )}
          </span>
        )}
      </div>
      {logs.message && <p className="text-sm">{logs.message}</p>}
      {logs.error && (
        <p className="text-sm text-danger-text" role="status">
          {logs.error}
        </p>
      )}
      {lines.length === 0 ? (
        <Empty>{t("partsB.podLogs.nothing")}</Empty>
      ) : (
        <div>
          <p className={LEGENDE}>
            {logs.truncated
              ? t("partsB.podLogs.lastLines", { n: lines.length })
              : t(
                  lines.length > 1
                    ? "partsB.podLogs.lines"
                    : "partsB.podLogs.line",
                  { n: lines.length },
                )}{" "}
            · {t("partsB.podLogs.masked")}
          </p>
          <pre
            className="raised mt-1 max-h-[480px] overflow-auto border border-line p-3 font-mono text-xs whitespace-pre-wrap break-all"
            data-testid="pod-log-lines"
          >
            {lines.join("\n")}
          </pre>
        </div>
      )}
    </div>
  );
}
