// SPDX-License-Identifier: Apache-2.0
import type { ArtifactHead } from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import type { MessageKey, useMessages } from "@/lib/i18n";
import { runDate } from "@/lib/schedule";

type Say = Pick<ReturnType<typeof useMessages>, "t" | "locale">;
export type Scheduled = NonNullable<ArtifactHead["schedule"]>;

/** When it runs next, or why it does not (S108-04): the Automations tab and the home say it alike. */
export function nextRunWords({ t, locale }: Say, schedule: Scheduled): string {
  if (schedule.state !== "on") return t(`shell.automations.state.${schedule.state}` satisfies MessageKey);
  return schedule.next_run_at ? runDate(schedule.next_run_at, schedule.timezone, locale) : "—";
}

/** How the last run its schedule started ended. */
export function lastRunWords({ t }: Say, schedule: Scheduled): string {
  return t(`shell.automations.last.${schedule.last_run_state ?? "none"}` satisfies MessageKey);
}

/** What it asks of its owner, as a short sentence; null when it asks nothing. */
export function attentionWords({ t }: Say, schedule: Scheduled): string | null {
  if (!schedule.attention) return null;
  const date = schedule.agreement_ends_at ? shortDate(schedule.agreement_ends_at) : "—";
  return t(`shell.automations.attention.${schedule.attention}` satisfies MessageKey, { date });
}
