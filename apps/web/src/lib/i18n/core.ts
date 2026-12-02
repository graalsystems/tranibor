// SPDX-License-Identifier: Apache-2.0
/**
 * The catalogue and the locale without React (ADR 0241): what a server component may import, the root
 * layout reading the cookie and translating its own few words. Hooks live in `index.ts`.
 */
import { storedName } from "../stored-names";
import { en, type MessageKey, type Messages } from "./en";

export type Locale = "en" | "fr";
export const LOCALES: readonly Locale[] = ["en", "fr"];

/**
 * Each language named in itself, for the picker: never read from a catalogue, which may not be loaded
 * yet (a person reading English has not fetched the French one).
 */
export const LANGUAGE_NAMES: Record<Locale, string> = {
  en: "English",
  fr: "Français", // lang: fr-ok
};
export const LOCALE_KEY = storedName("locale");
export type { MessageKey, Messages };

/** Tells every mounted `useMessages` that the locale, or a catalogue, changed. */
export const CHANGED = "tranibor:locale";

// English ships with the console; another language is a chunk of its own, fetched when someone reads it
// (the bundle budget: every reader would otherwise download every language).
const loaded: { en: Messages; fr?: Messages } = { en };

/** A promise React's `use` reads at once once settled: it carries its status, as React expects. */
type Tracked = Promise<void> & { status?: "fulfilled"; value?: undefined };

function settled(): Tracked {
  return Object.assign(Promise.resolve(), {
    status: "fulfilled" as const,
    value: undefined,
  });
}

// One promise per language, the same at every render (React's `use` needs it stable): English's is
// settled from the start.
const loading: Partial<Record<Locale, Tracked>> = { en: settled() };

/** The catalogues loaded so far: English always. */
export const CATALOGUES: Readonly<{ en: Messages; fr?: Messages }> = loaded;

export function catalogueLoaded(locale: Locale): boolean {
  return loaded[locale] !== undefined;
}

/** Fetches a language's catalogue once; every mounted reader re-renders in it when it arrives. */
export function loadCatalogue(locale: Locale): Promise<void> {
  let promise = loading[locale];
  if (!promise) {
    const pending: Tracked = import("./fr").then((module) => {
      loaded.fr = module.fr;
      pending.status = "fulfilled";
      if (typeof window !== "undefined")
        window.dispatchEvent(new Event(CHANGED));
    });
    promise = pending;
    loading[locale] = promise;
  }
  return promise;
}

export function isLocale(value: unknown): value is Locale {
  return value === "en" || value === "fr";
}

/** The locale a cookie value names, or English: what the root layout renders on the server. */
export function localeFromCookie(value: string | undefined): Locale {
  return isLocale(value) ? value : "en";
}

/** `{name}` placeholders in a message are replaced from `values`. */
export function translate(
  locale: Locale,
  key: MessageKey,
  values?: Record<string, string | number>,
): string {
  // A language not loaded yet reads in English until it is.
  const message = (loaded[locale] ?? en)[key];
  if (!values) return message;
  return message.replace(/\{(\w+)\}/g, (whole, name: string) =>
    name in values ? String(values[name]) : whole,
  );
}
