// SPDX-License-Identifier: Apache-2.0
/**
 * Numbers and dates as the customer reads them (S112-31): their language, their currency, their time zone,
 * all from `MyApp`. The console's `lib/format.ts` follows the console's locale and is not for here.
 */
import type { AppValue, MyApp } from "@tranibor/contracts/api";
import type { AppWords } from "@/lib/apps/i18n";

const intlLocale = (app: MyApp) => (app.language === "fr" ? "fr-FR" : "en-GB");

/** A time zone or a currency this phone does not know must not blank the screen. */
function formatted<T>(make: () => T, otherwise: T): T {
  try {
    return make();
  } catch {
    return otherwise;
  }
}

const WRITTEN = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/;
const OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/;

/** The day as the text says it, `YYYY-MM-DD`: never read through a conversion to UTC. */
export function dayOf(text: string | null | undefined): string | null {
  return WRITTEN.exec(text ?? "")?.[0].slice(0, 10) ?? null;
}

/** Today where the customer is, `YYYY-MM-DD`. */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  const parts = (zone?: string) =>
    new Intl.DateTimeFormat("en-CA", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
  return formatted(() => parts(timeZone), parts());
}

const atNoon = (day: string) => new Date(`${day}T12:00:00Z`);
const daysFrom = (from: string, to: string) =>
  Math.round((atNoon(to).getTime() - atNoon(from).getTime()) / 86_400_000);

function longDay(day: string, app: MyApp, today: string, weekday: boolean): string {
  return new Intl.DateTimeFormat(intlLocale(app), {
    timeZone: "UTC",
    day: "numeric",
    month: "long",
    ...(weekday ? { weekday: "long" } : {}),
    ...(day.slice(0, 4) === today.slice(0, 4) ? {} : { year: "numeric" }),
  }).format(atNoon(day));
}

/** The heading of a day of an agenda. */
export function dayHeading(day: string, app: MyApp, t: AppWords): string {
  const today = todayIn(app.time_zone);
  const away = daysFrom(today, day);
  if (away === 0) return t("appsBlocks.today");
  if (away === 1) return t("appsBlocks.tomorrow");
  return formatted(() => longDay(day, app, today, true), day);
}

/**
 * The time of a date-time, or "". With no offset it is the time written. With one, it is the customer's
 * time, and the day too when their day is not the day written.
 */
export function timeOf(text: string, app: MyApp): string {
  const written = WRITTEN.exec(text);
  if (!written?.[4]) return "";
  if (!OFFSET.test(text)) return `${written[4]}:${written[5]}`;
  const moment = new Date(text);
  return formatted(
    () =>
      new Intl.DateTimeFormat(intlLocale(app), {
        timeZone: app.time_zone,
        hour: "2-digit",
        minute: "2-digit",
        ...(todayIn(app.time_zone, moment) === dayOf(text)
          ? {}
          : { day: "numeric", month: "short" }),
      }).format(moment),
    `${written[4]}:${written[5]}`,
  );
}

/** A date in words: "tomorrow" and "in 3 days" when near, else the day and the month. */
export function dateWords(text: string, app: MyApp): string {
  const day = dayOf(text);
  if (!day) return text;
  const today = todayIn(app.time_zone);
  const away = daysFrom(today, day);
  const words = formatted(
    () =>
      Math.abs(away) <= 6
        ? new Intl.RelativeTimeFormat(intlLocale(app), { numeric: "auto" }).format(away, "day")
        : longDay(day, app, today, false),
    day,
  );
  return [words, timeOf(text, app)].filter(Boolean).join(", ");
}

export function valueText(value: AppValue | null | undefined, app: MyApp): string {
  const raw = value?.value;
  if (!value || raw === null || raw === undefined || raw === "") return "—";
  const text = String(raw);
  if (value.format === "money" || value.format === "number") {
    const number = typeof raw === "number" ? raw : Number(text);
    if (!Number.isFinite(number)) return text;
    return formatted(
      () =>
        new Intl.NumberFormat(
          intlLocale(app),
          value.format === "money" ? { style: "currency", currency: app.currency } : {},
        ).format(number),
      text,
    );
  }
  if (value.format === "date" || value.format === "datetime") {
    const day = dayOf(text);
    if (!day) return text;
    const said = formatted(() => longDay(day, app, todayIn(app.time_zone), false), day);
    return value.format === "datetime" ? [said, timeOf(text, app)].filter(Boolean).join(", ") : said;
  }
  return text;
}

/**
 * A `tel:` address of a leading `+` and digits only: the number may come from a stranger. A text with `*`
 * or `#` is a command to the dialler (`*21*…#` forwards every call): no link, it stays text.
 */
export function telHref(phone: string): string | null {
  if (/[*#]/.test(phone)) return null;
  const kept = phone.replace(/[^+\d]/g, "");
  const digits = kept.replaceAll("+", "");
  return digits ? `tel:${kept.startsWith("+") ? "+" : ""}${digits}` : null;
}

/** A `mailto:` to one address, which can add no subject nor other recipient; null when it is not one. */
export function mailHref(email: string): string | null {
  return /^[^\s@,;?&#%<>"]+@[^\s@,;?&#%<>"]+$/.test(email)
    ? `mailto:${encodeURIComponent(email).replace("%40", "@")}`
    : null;
}
