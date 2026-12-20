// SPDX-License-Identifier: Apache-2.0
/**
 * A schedule is a sentence (ADR 0338 §3): the console offers days of the week and a time, or a day of the month and
 * a time, in the person's time zone, and stores the cron it makes; it shows a cron as a sentence when it can read
 * it, else as is with a note. The API takes and gives five-field crons (`m h dom mon dow`), read by the server in
 * the schedule's time zone; this module never decides when a run starts, it only says it.
 */
import { translate, type Locale, type MessageKey } from "./i18n/core";

/** The schedule a person starts from: every Monday at seven. */
export const DEFAULT_CRON = "0 7 * * 1";

/** What the form makes: chosen days of the week at a time, or a day of the month at a time. */
export type ScheduleDraft = {
  repeat: "weekly" | "monthly";
  /** `weekly`: cron numbers, Sunday = 0, at least one. */
  days: number[];
  /** `monthly`: 1 to 28, a day every month has. */
  dayOfMonth: number;
  /** `HH:MM`, in the schedule's time zone. */
  time: string;
};

/** A cron the console reads: one minute, the hours it fires at, and on which days. */
type ReadCron =
  | { kind: "hourly"; minute: number }
  | { kind: "weekly"; minute: number; hours: number[]; days: number[] }
  | { kind: "monthly"; minute: number; hours: number[]; dayOfMonth: number };

const DAY_NAMES = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
/** The console's week: Monday first. */
export const WEEK_ORDER = [1, 2, 3, 4, 5, 6, 0];
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];

/** A whole number written as such (no sign, no step), within bounds, else null. */
function number(field: string, min: number, max: number): number | null {
  if (!/^\d{1,2}$/.test(field)) return null;
  const n = Number(field);
  return n >= min && n <= max ? n : null;
}

/** A day of the week: 0-7 (7 is Sunday again) or its three-letter name. */
function weekday(field: string): number | null {
  const named = DAY_NAMES.indexOf(field.toUpperCase());
  if (named >= 0) return named;
  const n = number(field, 0, 7);
  return n === null ? null : n % 7;
}

/** A list of values and ranges (`1,3-5`), each read by `one`; null when any part is not one. */
function list(field: string, one: (part: string) => number | null): number[] | null {
  const values = new Set<number>();
  for (const part of field.split(",")) {
    const [from, to, ...rest] = part.split("-");
    if (from === undefined || rest.length > 0) return null;
    const first = one(from);
    if (first === null) return null;
    if (to === undefined) {
      values.add(first);
      continue;
    }
    const last = one(to);
    if (last === null || last < first) return null;
    for (let n = first; n <= last; n += 1) values.add(n);
  }
  return [...values].sort((a, b) => a - b);
}

/**
 * The cron as the console reads it, or null: a fixed minute, fixed hours (or every hour of every day), any month,
 * and either days of the week or one day of the month, never both (cron would then mean either of them).
 */
function readCron(cron: string): ReadCron | null {
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) return null;
  const [m, h, dom, month, dow] = fields as [string, string, string, string, string];
  const minute = number(m, 0, 59);
  if (minute === null || month !== "*") return null;
  if (h === "*") return dom === "*" && dow === "*" ? { kind: "hourly", minute } : null;
  const hours = list(h, (part) => number(part, 0, 23));
  if (hours === null) return null;
  if (dom !== "*") {
    const dayOfMonth = number(dom, 1, 31);
    return dayOfMonth !== null && dow === "*" ? { kind: "monthly", minute, hours, dayOfMonth } : null;
  }
  if (dow === "*") return { kind: "weekly", minute, hours, days: ALL_DAYS };
  // `0-7` and `7` name Sunday twice: the set is what counts.
  const days = list(dow, (part) => {
    const n = number(part, 0, 7);
    return n !== null ? n : weekday(part);
  });
  return days === null ? null : { kind: "weekly", minute, hours, days: [...new Set(days.map((d) => d % 7))].sort((a, b) => a - b) };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** The form's choice a cron is, or null when the form cannot make it (it is then edited as a cron). */
export function draftOfCron(cron: string): ScheduleDraft | null {
  const read = readCron(cron);
  if (read === null || read.kind === "hourly" || read.hours.length !== 1) return null;
  const time = `${pad(read.hours[0]!)}:${pad(read.minute)}`;
  if (read.kind === "monthly")
    return read.dayOfMonth <= 28 ? { repeat: "monthly", days: [1], dayOfMonth: read.dayOfMonth, time } : null;
  return { repeat: "weekly", days: read.days, dayOfMonth: 1, time };
}

/** The cron of the form's choice: `m h * * dow` or `m h dom * *`. */
export function cronOfDraft(draft: ScheduleDraft): string {
  const [h, m] = (draft.time || "00:00").split(":").map((part) => Number.parseInt(part, 10));
  const hour = Number.isFinite(h) ? Math.min(23, Math.max(0, h!)) : 0;
  const minute = Number.isFinite(m) ? Math.min(59, Math.max(0, m!)) : 0;
  if (draft.repeat === "monthly") return `${minute} ${hour} ${Math.min(28, Math.max(1, Math.trunc(draft.dayOfMonth) || 1))} * *`;
  const days = [...new Set(draft.days.map((d) => ((d % 7) + 7) % 7))].sort((a, b) => a - b);
  if (days.length === 0 || days.length === 7) return `${minute} ${hour} * * ${days.length === 0 ? "1" : "*"}`;
  return `${minute} ${hour} * * ${days.join(",")}`;
}

/** The `Intl` locale of a console locale: British English, metropolitan French (as `lib/format`). */
export function intlOf(locale: Locale): string {
  return locale === "fr" ? "fr-FR" : "en-GB";
}

const EVERY_DAY: MessageKey[] = [
  "lib.schedule.day.0",
  "lib.schedule.day.1",
  "lib.schedule.day.2",
  "lib.schedule.day.3",
  "lib.schedule.day.4",
  "lib.schedule.day.5",
  "lib.schedule.day.6",
];

const ORDINALS: Record<string, MessageKey> = {
  one: "lib.schedule.ordinal.one",
  two: "lib.schedule.ordinal.two",
  few: "lib.schedule.ordinal.few",
};

/** `1st`, `2nd`, `1er`: a day of the month in words, by the language's own ordinal rule. */
function ordinal(locale: Locale, n: number): string {
  const rule = new Intl.PluralRules(intlOf(locale), { type: "ordinal" }).select(n);
  return translate(locale, ORDINALS[rule] ?? "lib.schedule.ordinal.other", { n });
}

function and(locale: Locale, items: string[]): string {
  return new Intl.ListFormat(intlOf(locale), { style: "long", type: "conjunction" }).format(items);
}

/** What `describeSchedule` says: a sentence when the console reads the cron, else the cron as is with a note. */
export type ScheduleSentence = { readable: boolean; sentence: string };

/**
 * A cron in words, in the console's language: "Every Thursday at 13:00 (Europe/Paris)", "On the 1st of every month
 * at 9:00". The time zone is the schedule's; it is left out when none is given. A cron the console cannot read is
 * given back as is, with a note that says so: never guessed.
 */
export function describeSchedule(cron: string, timezone: string | null | undefined, locale: Locale): ScheduleSentence {
  const zone = timezone?.trim() ? ` (${timezone.trim()})` : "";
  const read = readCron(cron);
  if (read === null) return { readable: false, sentence: translate(locale, "lib.schedule.asIs", { cron: `${cron.trim()}${zone}` }) };
  if (read.kind === "hourly") return { readable: true, sentence: `${translate(locale, "lib.schedule.hourly", { minute: read.minute })}${zone}` };
  const time = and(
    locale,
    read.hours.map((h) => translate(locale, "lib.schedule.time", { h, mm: pad(read.minute) })),
  );
  let sentence: string;
  if (read.kind === "monthly") sentence = translate(locale, "lib.schedule.monthly", { day: ordinal(locale, read.dayOfMonth), time });
  else if (read.days.length === 7) sentence = translate(locale, "lib.schedule.daily", { time });
  else if (read.days.join(",") === "1,2,3,4,5") sentence = translate(locale, "lib.schedule.weekdays", { time });
  else {
    const days = WEEK_ORDER.filter((d) => read.days.includes(d)).map((d) => translate(locale, EVERY_DAY[d]!));
    sentence = translate(locale, "lib.schedule.weekly", { days: and(locale, days), time });
  }
  return { readable: true, sentence: `${sentence}${zone}` };
}

/** The wall clock of an instant in a time zone, as numbers (month 1-12). */
function wallClock(instant: number, zone: string): { y: number; mo: number; d: number; h: number; mi: number } {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    hourCycle: "h23",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
  }).formatToParts(new Date(instant));
  const get = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((p) => p.type === type)?.value ?? 0);
  return { y: get("year"), mo: get("month"), d: get("day"), h: get("hour") % 24, mi: get("minute") };
}

/** How far a zone's wall clock is ahead of UTC at an instant, in milliseconds. */
function offset(instant: number, zone: string): number {
  const w = wallClock(instant, zone);
  return Date.UTC(w.y, w.mo - 1, w.d, w.h, w.mi) - Math.floor(instant / 60_000) * 60_000;
}

/** The instant a wall-clock time of a zone names (the later reading when a clock change makes it twice). */
function instantOf(y: number, mo: number, d: number, h: number, mi: number, zone: string): number {
  const asUtc = Date.UTC(y, mo - 1, d, h, mi);
  const first = asUtc - offset(asUtc, zone);
  const second = asUtc - offset(first, zone);
  return second;
}

/**
 * When a schedule fires next after `from`, by its cron in its time zone, or null when the console cannot read the
 * cron or the zone. An estimate for the person's eyes, used only where the API gives no next run (a task's
 * subscription): the server's scheduler decides, and a clock change may move a run by an hour.
 */
export function nextRun(cron: string, timezone: string, from: Date = new Date()): Date | null {
  const read = readCron(cron);
  if (read === null) return null;
  const zone = timezone.trim() || "UTC";
  let today: { y: number; mo: number; d: number };
  try {
    today = wallClock(from.getTime(), zone);
  } catch {
    return null;
  }
  const hours = read.kind === "hourly" ? Array.from({ length: 24 }, (_, h) => h) : read.hours;
  // A day of the month every month has is reached within a year; a weekday within a week.
  for (let ahead = 0; ahead <= 366; ahead += 1) {
    const day = new Date(Date.UTC(today.y, today.mo - 1, today.d + ahead));
    const [y, mo, d, dow] = [day.getUTCFullYear(), day.getUTCMonth() + 1, day.getUTCDate(), day.getUTCDay()];
    if (read.kind === "weekly" && !read.days.includes(dow)) continue;
    if (read.kind === "monthly" && read.dayOfMonth !== d) continue;
    for (const h of hours) {
      const at = instantOf(y, mo, d, h, read.minute, zone);
      if (at > from.getTime()) return new Date(at);
    }
  }
  return null;
}

/** A run's moment, in the schedule's time zone: "Thursday 24 December at 13:00". */
export function runDate(instant: Date | string, timezone: string | null | undefined, locale: Locale): string {
  const date = typeof instant === "string" ? new Date(instant) : instant;
  const options: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" };
  try {
    return new Intl.DateTimeFormat(intlOf(locale), { ...options, timeZone: timezone?.trim() || "UTC" }).format(date);
  } catch {
    return new Intl.DateTimeFormat(intlOf(locale), options).format(date);
  }
}

/** The browser's time zone, the one a person starts from; UTC when the browser does not say. */
export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** The time zones a person may pick: UTC, their own, then every zone the browser knows. */
export function timezones(current?: string): string[] {
  let known: string[] = [];
  try {
    known = (Intl as unknown as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  } catch {
    known = [];
  }
  return Array.from(new Set([...(current ? [current] : []), "UTC", browserTimezone(), ...known]));
}
