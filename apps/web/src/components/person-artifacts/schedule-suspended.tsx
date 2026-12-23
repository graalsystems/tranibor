// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ArtifactSchedule } from "@tranibor/contracts/api";
import { fullDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { describeSchedule } from "@/lib/schedule";

/**
 * What the owner reads of a schedule an administrator suspended (S108-03, ADR 0356 §4): since when, why, who can lift
 * it, and what stays theirs. The schedule's controls are disabled beside it; the server refuses them anyway.
 */
export function ScheduleSuspended({ schedule }: { schedule: ArtifactSchedule }) {
  const { t, locale } = useMessages();
  if (!schedule.suspended) return null;
  return (
    <div role="status" className="space-y-1" data-testid="automation-schedule-suspended">
      <p className="text-sm font-medium text-danger-text">
        {t("shell.automation.schedule.suspended", { when: fullDate(schedule.suspended.at), why: schedule.suspended.reason })}
      </p>
      <p className="text-xs text-ink-muted">
        {t("shell.automation.schedule.suspendedHint", { schedule: describeSchedule(schedule.cron, schedule.timezone, locale).sentence })}
      </p>
    </div>
  );
}
