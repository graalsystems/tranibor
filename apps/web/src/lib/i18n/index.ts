// SPDX-License-Identifier: Apache-2.0
/**
 * The console's messages, in English and French (S63-53, ADR 0241). The locale is the stored choice
 * (`tranibor.locale`), else the browser's language (`fr*` is French), else English. The choice is also
 * kept in a cookie of the same name, which the root layout reads: the server and the first client
 * render use it (`LocaleProvider`), so a person who chose French gets a French first paint and no
 * hydration mismatch; without the cookie they are English, and the detected locale applies right after.
 */
import { useCallback, useContext, useSyncExternalStore } from "react";
import {
  catalogueLoaded,
  CHANGED,
  isLocale,
  loadCatalogue,
  LOCALE_KEY,
  translate,
  type Locale,
  type MessageKey,
} from "./core";
import { LocaleContext } from "./locale-provider";

export {
  CATALOGUES,
  LANGUAGE_NAMES,
  catalogueLoaded,
  loadCatalogue,
  LOCALE_KEY,
  LOCALES,
  localeFromCookie,
  translate,
} from "./core";
export type { Locale, MessageKey, Messages } from "./core";
export { LocaleProvider } from "./locale-provider";

/** The organisation's language (ADR 0241): the session sets it once it has read the organisation. */
let organisationLocale: Locale | null = null;

/** The session names the organisation's language, or none (`null`: each person's browser decides). */
export function setOrganisationLocale(locale: string | null | undefined): void {
  const next = isLocale(locale) ? locale : null;
  if (next === organisationLocale) return;
  organisationLocale = next;
  if (typeof window !== "undefined") window.dispatchEvent(new Event(CHANGED));
}

/**
 * The locale for this browser: the person's stored choice, else the organisation's language, else
 * `navigator.language`, else English.
 */
export function detectLocale(): Locale {
  if (typeof window === "undefined") return "en";
  try {
    const stored = window.localStorage.getItem(LOCALE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    // A refused storage: fall through to the organisation's language.
  }
  if (organisationLocale) return organisationLocale;
  const language =
    typeof navigator === "undefined" ? "" : (navigator.language ?? "");
  return language.toLowerCase().startsWith("fr") ? "fr" : "en";
}

/**
 * Stores the person's choice (storage and cookie) and tells every mounted `useMessages`, once that
 * language's catalogue is there (at once when it already is).
 */
export function setLocale(locale: Locale): void {
  if (!catalogueLoaded(locale)) {
    void loadCatalogue(locale).then(() => setLocale(locale));
    return;
  }
  try {
    window.localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    // Kept for this page view only through the event below.
  }
  // A year, the whole site, never sent to another one: the root layout's first render reads it.
  document.cookie = `${LOCALE_KEY}=${locale}; path=/; max-age=31536000; samesite=lax`;
  document.documentElement.lang = locale;
  window.dispatchEvent(new Event(CHANGED));
}

// The locale the last render resolved, for the formatting helpers that are no hook (`lib/format`,
// `tl`). Written by `useMessages` during a client render, never on the server, where one module serves
// every request: the server formats in English, and so does the hydrating render, so both agree.
let rendered: Locale = "en";

function noteRendered(locale: Locale): void {
  rendered = locale;
}

/** The locale a helper called during a render formats in (see `rendered`). */
export function renderedLocale(): Locale {
  return typeof window === "undefined" ? "en" : rendered;
}

/** `translate` in the rendered locale: for a `lib/` helper that builds a sentence outside a hook. */
export function tl(
  key: MessageKey,
  values?: Record<string, string | number>,
): string {
  return translate(renderedLocale(), key, values);
}

/**
 * The detected locale once its catalogue is there, English until then: the catalogue's arrival (an
 * event) moves the snapshot, so every reader re-renders in it.
 */
function readableLocale(): Locale {
  const locale = detectLocale();
  if (catalogueLoaded(locale)) return locale;
  void loadCatalogue(locale);
  return "en";
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useMessages(): {
  locale: Locale;
  t: (key: MessageKey, values?: Record<string, string | number>) => string;
  setLocale: (locale: Locale) => void;
} {
  const { initial, hydrated } = useContext(LocaleContext);
  const locale = useSyncExternalStore<Locale>(
    subscribe,
    readableLocale,
    () => initial,
  );
  // Dates and numbers stay English through hydration (the server cannot know the browser's language),
  // then follow: the provider's `hydrated` re-renders every reader once it flips.
  if (typeof window !== "undefined") noteRendered(hydrated ? locale : "en");
  const t = useCallback(
    (key: MessageKey, values?: Record<string, string | number>) =>
      translate(locale, key, values),
    [locale],
  );
  return { locale, t, setLocale };
}
