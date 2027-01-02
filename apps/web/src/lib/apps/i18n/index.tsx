// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The words of the pages under `/a/` (S112-12). Their language is the app's, `MyApp.language`, or
 * `PublicApp.language` before there is a session: never the browser's, nor the choice a person made in the
 * console. Only that language is downloaded. Nothing here may import `@/lib/i18n` (`tests/apps-imports.test.ts`).
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { fillMessage } from "@/lib/fill-message";
import type { AppMessageKey, AppMessages } from "./en";

export type { AppMessageKey, AppMessages };
export type AppLanguage = "en" | "fr";
export type AppWords = (
  key: AppMessageKey,
  values?: Record<string, string | number>,
) => string;

const FETCH: Record<AppLanguage, () => Promise<AppMessages>> = {
  en: () => import("./en").then((module) => module.appEn),
  fr: () => import("./fr").then((module) => module.appFr),
};

const loaded: Partial<Record<AppLanguage, AppMessages>> = {};
const loading: Partial<Record<AppLanguage, Promise<void>>> = {};

/** Fetches a language once; a fetch that failed, on a poor network, is tried again when asked again. */
export function loadAppMessages(language: AppLanguage): Promise<void> {
  return (loading[language] ??= FETCH[language]().then(
    (messages) => {
      loaded[language] = messages;
    },
    (error: unknown) => {
      delete loading[language];
      throw error;
    },
  ));
}

const Language = createContext<AppLanguage | null>(null);

/** What is under it reads in `language`; `fallback` shows until that language is there. */
export function AppMessagesProvider({
  language,
  fallback = null,
  children,
}: {
  language: AppLanguage;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const [, setArrived] = useState(0);
  useEffect(() => {
    let wanted = true;
    const load = () =>
      void loadAppMessages(language).then(
        () => wanted && setArrived((n) => n + 1),
        () => {},
      );
    load();
    window.addEventListener("online", load);
    return () => {
      wanted = false;
      window.removeEventListener("online", load);
    };
  }, [language]);
  if (!loaded[language]) return fallback;
  return <Language.Provider value={language}>{children}</Language.Provider>;
}

export function useAppMessages(): { locale: AppLanguage; t: AppWords } {
  const locale = useContext(Language);
  if (!locale)
    throw new Error("useAppMessages needs an AppMessagesProvider above it");
  const t = useCallback<AppWords>(
    (key, values) => fillMessage(loaded[locale]![key], values),
    [locale],
  );
  return { locale, t };
}
