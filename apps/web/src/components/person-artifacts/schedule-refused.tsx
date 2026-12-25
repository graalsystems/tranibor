// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ScheduleRefusedRead } from "@tranibor/contracts/api";
import { useQuery } from "@tanstack/react-query";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/**
 * The reads of revision `version` a scheduled run cannot make (S108-02, ADR 0356 §3): the organisation forbids them, or
 * an administrator keeps their connector off schedules. Read under the agreement's key, so that whatever refreshes the
 * agreement refreshes it; empty while loading and when that route cannot answer, where the server still refuses.
 */
export function useRefusedReads(artifact: string, version: number): ScheduleRefusedRead[] {
  const read = useQuery({
    queryKey: ["artifact-delegation", artifact, version],
    queryFn: () => assistantsApi.artifactDelegation(artifact, version),
    retry: false,
  });
  return read.data?.refused_reads ?? [];
}

/** Which reads the schedule cannot make and why, that a run by hand makes them, and what to do. */
export function ScheduleRefused({ reads, id }: { reads: ScheduleRefusedRead[]; id: string }) {
  const { t } = useMessages();
  if (reads.length === 0) return null;
  return (
    <div id={id} role="status" className="space-y-1 text-xs text-ink-muted" data-testid="schedule-refused">
      <p className="font-medium text-danger-text">{t("shell.automation.offSchedule.title")}</p>
      <ul className="list-inside list-disc space-y-0.5">
        {reads.map((one) => (
          <li key={`${one.connector}/${one.operation}`} data-code={one.code}>
            {t(`shell.automation.offSchedule.${one.code}`, { operation: one.operation, connector: one.connector })}
          </li>
        ))}
      </ul>
      <p>{t("shell.automation.offSchedule.next")}</p>
    </div>
  );
}
