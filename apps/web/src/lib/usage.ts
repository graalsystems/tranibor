// SPDX-License-Identifier: Apache-2.0
/** What the usage page reads in a report (ADR 0383): months in words, and which of them have a figure. */
import { intlLocale, toSentenceCase } from "./format";
import type { UsageMonth } from "./types";

/** A month of the report, `2026-12`, in words: "December 2026". Its days are UTC days. */
export function monthName(month: string): string {
  return toSentenceCase(
    new Intl.DateTimeFormat(intlLocale(), { month: "long", year: "numeric", timeZone: "UTC" }).format(
      new Date(`${month}-01T00:00:00Z`),
    ),
  );
}

/** An instant's day, in UTC as the months are: a local date could name the day before the month begins. */
export function utcDay(instant: string): string {
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium", timeZone: "UTC" }).format(new Date(instant));
}

/** An instant, said to be UTC. */
export function utcInstant(instant: string): string {
  const text = new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(
    new Date(instant),
  );
  return `${text} UTC`;
}

/** A count or a number of hours, with the locale's separators. */
export function figure(value: number): string {
  return new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }).format(value);
}

/**
 * The report's months, latest first, and the oldest ones nobody recorded as one span: an instance updated last
 * month has eleven of them, and a row each would hide the month that has figures.
 */
export function latestFirst(months: readonly UsageMonth[]): {
  recorded: UsageMonth[];
  unrecorded: { from: string; to: string } | null;
} {
  const first = months.findIndex((month) => month.figures);
  const cut = first === -1 ? months.length : first;
  return {
    recorded: months.slice(cut).reverse(),
    unrecorded: cut > 0 ? { from: months[0]!.month, to: months[cut - 1]!.month } : null,
  };
}

/**
 * What is said of `recorded_from`: nothing when the month was recorded from its first instant; `partial` when
 * people active before it are missing; `born` when the organisation itself began that day.
 */
export function recordedSince(month: UsageMonth): "partial" | "born" | null {
  if (!month.recorded_from) return null;
  if (month.people_partial) return "partial";
  return new Date(month.recorded_from).getTime() > new Date(`${month.start}T00:00:00Z`).getTime() ? "born" : null;
}

/** The organisation was created in the first month that has figures: before it, there was nothing to record. */
export function bornIn(months: readonly UsageMonth[]): boolean {
  const first = months.find((month) => month.figures);
  return !!first && recordedSince(first) === "born";
}
