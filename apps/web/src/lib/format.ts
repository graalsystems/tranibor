// SPDX-License-Identifier: Apache-2.0
/**
 * Formatting: money, tokens, durations, relative dates. Used everywhere, tested. Dates, numbers and
 * the few words here follow the locale the render resolved (`renderedLocale`, ADR 0241): English on the
 * server and through hydration, the person's language after.
 */
import { renderedLocale, tl } from "./i18n";

/** The `Intl` locale of the console's locale: British English, metropolitan French. */
export function intlLocale(): string {
  return renderedLocale() === "fr" ? "fr-FR" : "en-GB";
}

export function eur(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat(intlLocale(), { style: "currency", currency: "EUR" }).format(value);
}

export function usd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat(intlLocale(), { style: "currency", currency: "USD" }).format(value);
}

export function tokens(value: number | null | undefined): string {
  if (!value) return "0";
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)} M`;
  if (value >= 1_000) return `${Math.round(value / 1_000)} k`;
  return String(value);
}

export function duration(seconds: number | null | undefined): string {
  if (!seconds) return "—";
  const total = Math.round(seconds);
  const days = Math.floor(total / 86_400);
  const hours = Math.floor((total % 86_400) / 3_600);
  const minutes = Math.floor((total % 3_600) / 60);
  if (days) return tl("lib.format.days", { days, hours });
  if (hours) return tl("lib.format.hours", { hours, minutes });
  if (minutes) return tl("lib.format.minutes", { minutes });
  return tl("lib.format.seconds", { seconds: total });
}

export function relative(timestamp: string | null | undefined): string {
  if (!timestamp) return "—";
  const delta = (Date.now() - new Date(timestamp).getTime()) / 1000;
  const format = new Intl.RelativeTimeFormat(intlLocale(), { numeric: "auto" });
  const units: Array<[Intl.RelativeTimeFormatUnit, number]> = [
    ["year", 31_536_000],
    ["month", 2_592_000],
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(delta) >= size) return format.format(-Math.round(delta / size), unit);
  }
  return format.format(-Math.round(delta), "second");
}

/** Whether a moment is behind us: a due date that has passed. */
export function isPast(timestamp: string, now: number = Date.now()): boolean {
  return new Date(timestamp).getTime() < now;
}

export function shortDate(timestamp: string | null | undefined): string {
  if (!timestamp) return "—";
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "short", timeStyle: "short" }).format(
    new Date(timestamp),
  );
}

/** The time of day (`14:05`) when the moment is today, else the date; for the stamp under a message. */
export function clockOrDate(timestamp: string): string {
  const moment = new Date(timestamp);
  const today = moment.toDateString() === new Date().toDateString();
  return new Intl.DateTimeFormat(intlLocale(), today ? { timeStyle: "short" } : { dateStyle: "medium" }).format(moment);
}

/** The day and the time, for a deadline: "28 Dec 2026, 14:04". */
export function dayAndTime(timestamp: string): string {
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "medium", timeStyle: "short" }).format(new Date(timestamp));
}

/** The full date and time, for a `title`. */
export function fullDate(timestamp: string): string {
  return new Intl.DateTimeFormat(intlLocale(), { dateStyle: "full", timeStyle: "short" }).format(new Date(timestamp));
}

/**
 * A status code read by a person (S23-11): `rolled_back` becomes "rolled back", `FAILED` becomes
 * "failed". The console showed the API's codes as they were when the status had no label.
 */
export function libelleDeCode(code: string): string {
  return code.replace(/_/g, " ").toLowerCase();
}

/**
 * Sentence case for a label built from a code or a lowercase phrase (ADR 0048): the first letter
 * only, the rest as it is: `release train` becomes "Release train", `ci_green` stays `ci_green`
 * where it is shown as code.
 */
export function toSentenceCase(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The segments between backticks in an engine sentence (`refiner`, `spec_markdown`): code. */
export function segmentsDeCode(text: string): { code: boolean; text: string }[] {
  return text
    .split("`")
    .map((morceau, index) => ({ code: index % 2 === 1, text: morceau }))
    .filter((segment) => segment.text !== "");
}

/** A ratio shown as a percentage, without false precision. */
export function percent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)} %`;
}

/**
 * Names in a sentence that stays one line however many there are: all of them up to `max`, past it
 * the first `max - 1` and how many more ("a, b and 6 more"). A card, a row or a badge never grows
 * with the organisation's projects; the full list is one gesture away (a panel, a detail page).
 */
export function someOf(names: string[], max = 3): string {
  if (names.length <= max) return names.join(", ");
  const head = names.slice(0, Math.max(1, max - 1));
  return tl("lib.format.andMore", { names: head.join(", "), n: names.length - head.length });
}
