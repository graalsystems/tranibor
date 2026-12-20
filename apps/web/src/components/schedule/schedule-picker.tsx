// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState, type ReactNode } from "react";
import { Input, LEGENDE, Select } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  cronOfDraft,
  DEFAULT_CRON,
  describeSchedule,
  draftOfCron,
  runDate,
  timezones,
  WEEK_ORDER,
  type ScheduleDraft,
} from "@/lib/schedule";

export type ScheduleValue = { cron: string; timezone: string };

const DAY: MessageKey[] = [
  "lib.knowledge.day.0",
  "lib.knowledge.day.1",
  "lib.knowledge.day.2",
  "lib.knowledge.day.3",
  "lib.knowledge.day.4",
  "lib.knowledge.day.5",
  "lib.knowledge.day.6",
];
const DAY_SHORT: MessageKey[] = [
  "lib.knowledge.dayShort.0",
  "lib.knowledge.dayShort.1",
  "lib.knowledge.dayShort.2",
  "lib.knowledge.dayShort.3",
  "lib.knowledge.dayShort.4",
  "lib.knowledge.dayShort.5",
  "lib.knowledge.dayShort.6",
];

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-[8rem] flex-col gap-1">
      <span className={LEGENDE}>{label}</span>
      {children}
    </label>
  );
}

/**
 * A schedule chosen as a sentence (ADR 0338 §3): every week on chosen days at a time, or every month on a day at a
 * time, in a time zone (the person's own to start with), with what it means said under it. It hands back the cron
 * the API stores. A cron the form cannot make (one set through the API) opens the "advanced" field, where a cron is
 * typed as is; the sentence under it still says it when it can.
 */
export function SchedulePicker({ value, onChange }: { value: ScheduleValue; onChange: (next: ScheduleValue) => void }) {
  const { t, locale } = useMessages();
  const made = draftOfCron(value.cron);
  const [draft, setDraft] = useState<ScheduleDraft>(made ?? draftOfCron(DEFAULT_CRON)!);
  const [advanced, setAdvanced] = useState(made === null);
  const said = describeSchedule(value.cron, value.timezone, locale);

  function choose(patch: Partial<ScheduleDraft>) {
    const next = { ...draft, ...patch };
    setDraft(next);
    onChange({ cron: cronOfDraft(next), timezone: value.timezone });
  }
  function toggle(day: number) {
    const days = draft.days.includes(day) ? draft.days.filter((d) => d !== day) : [...draft.days, day];
    // A week with no day would never run: the last day stays chosen.
    if (days.length > 0) choose({ days });
  }
  function type(cron: string) {
    const read = draftOfCron(cron);
    if (read) setDraft(read);
    onChange({ cron, timezone: value.timezone });
  }

  return (
    <fieldset className="space-y-2 rounded border border-line p-3" data-testid="schedule-picker">
      <legend className="px-1 text-xs font-semibold text-ink">{t("shell.schedule.legend")}</legend>
      <div className="flex flex-wrap items-end gap-3">
        <Labelled label={t("shell.schedule.repeat")}>
          <Select value={draft.repeat} onChange={(e) => choose({ repeat: e.target.value as ScheduleDraft["repeat"] })}>
            <option value="weekly">{t("shell.schedule.weekly")}</option>
            <option value="monthly">{t("shell.schedule.monthly")}</option>
          </Select>
        </Labelled>
        {draft.repeat === "monthly" && (
          <Labelled label={t("shell.schedule.dayOfMonth")}>
            <Select value={String(draft.dayOfMonth)} onChange={(e) => choose({ dayOfMonth: Number(e.target.value) })}>
              {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </Select>
          </Labelled>
        )}
        <Labelled label={t("shell.schedule.time")}>
          <Input type="time" required value={draft.time} onChange={(e) => e.target.value && choose({ time: e.target.value })} />
        </Labelled>
        <Labelled label={t("shell.schedule.timezone")}>
          <Select value={value.timezone} onChange={(e) => onChange({ cron: value.cron, timezone: e.target.value })}>
            {timezones(value.timezone).map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </Select>
        </Labelled>
      </div>
      {draft.repeat === "weekly" && (
        <div role="group" aria-label={t("shell.schedule.days")} className="flex flex-wrap gap-2 text-xs">
          {WEEK_ORDER.map((day) => (
            <label key={day} className="flex items-center gap-1 rounded border border-line px-2 py-1">
              <input type="checkbox" aria-label={t(DAY[day]!)} checked={draft.days.includes(day)} onChange={() => toggle(day)} />
              <span aria-hidden>{t(DAY_SHORT[day]!)}</span>
            </label>
          ))}
        </div>
      )}
      <p className="text-sm text-ink" aria-live="polite" data-testid="schedule-picker-sentence">
        {said.sentence}
      </p>
      <details open={advanced} onToggle={(e) => setAdvanced((e.target as HTMLDetailsElement).open)}>
        <summary className="cursor-pointer text-xs text-ink-muted">{t("shell.schedule.advanced")}</summary>
        <div className="mt-2 space-y-1">
          <Labelled label={t("shell.schedule.cron")}>
            <Input className="font-mono" placeholder={DEFAULT_CRON} value={value.cron} onChange={(e) => type(e.target.value)} />
          </Labelled>
          {made === null && <p className="text-xs text-ink-muted">{t("shell.schedule.custom")}</p>}
        </div>
      </details>
    </fieldset>
  );
}

/**
 * A schedule as a person reads it: its sentence in its time zone and, when known, its next run in that zone. A cron
 * the console cannot read is shown as is, with a note that says so.
 */
export function ScheduleText({ cron, timezone, next }: { cron: string; timezone: string; next?: Date | string | null }) {
  const { t, locale } = useMessages();
  const said = describeSchedule(cron, timezone, locale);
  return (
    <span data-testid="schedule-text" data-readable={said.readable}>
      {next ? t("shell.schedule.withNext", { schedule: said.sentence, when: runDate(next, timezone, locale) }) : said.sentence}
    </span>
  );
}
