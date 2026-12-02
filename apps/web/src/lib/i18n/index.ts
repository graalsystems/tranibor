// SPDX-License-Identifier: Apache-2.0
/**
 * The messages of the Ask screens, in English and French (S63-53). The locale is the stored choice
 * (`tranibor.locale`), else the browser's language (`fr*` is French), else English. The server and
 * the first client render are English (no hydration mismatch); the stored choice applies right after.
 */
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { storedName } from "../stored-names";
import { en, type MessageKey, type Messages } from "./en";
import { fr } from "./fr";

export type Locale = "en" | "fr";
export const LOCALES: readonly Locale[] = ["en", "fr"];
export const LOCALE_KEY = storedName("locale");
export type { MessageKey, Messages };

export const CATALOGUES: Record<Locale, Messages> = { en, fr };

const CHANGED = "tranibor:locale";

function isLocale(value: unknown): value is Locale {
  return value === "en" || value === "fr";
}

/** The locale for this browser: the stored choice, else `navigator.language`, else English. */
export function detectLocale(): Locale {
  if (typeof window === "undefined") return "en";
  try {
    const stored = window.localStorage.getItem(LOCALE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    // A refused storage: fall through to the browser's language.
  }
  const language = typeof navigator === "undefined" ? "" : (navigator.language ?? "");
  return language.toLowerCase().startsWith("fr") ? "fr" : "en";
}

/** Stores the person's choice and tells every mounted `useMessages`. */
export function setLocale(locale: Locale): void {
  try {
    window.localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    // Kept for this page view only through the event below.
  }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** `{name}` placeholders in a message are replaced from `values`. */
export function translate(locale: Locale, key: MessageKey, values?: Record<string, string | number>): string {
  const message = CATALOGUES[locale][key];
  if (!values) return message;
  return message.replace(/\{(\w+)\}/g, (whole, name: string) => (name in values ? String(values[name]) : whole));
}

export function useMessages(): {
  locale: Locale;
  t: (key: MessageKey, values?: Record<string, string | number>) => string;
  setLocale: (locale: Locale) => void;
} {
  const locale = useSyncExternalStore<Locale>(subscribe, detectLocale, () => "en");
  // The page says which language it is in (screen readers, hyphenation), once the stored choice applies.
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  const t = useCallback((key: MessageKey, values?: Record<string, string | number>) => translate(locale, key, values), [locale]);
  return { locale, t, setLocale };
}
