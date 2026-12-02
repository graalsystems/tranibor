// SPDX-License-Identifier: Apache-2.0
"use client";
/** The cookie's locale, carried from the root layout (a server component) to every `useMessages`. */
import {
  createContext,
  type ReactNode,
  use,
  useSyncExternalStore,
} from "react";
import { loadCatalogue, type Locale } from "./core";

/**
 * What the server rendered in (`initial`, the cookie's locale) and whether hydration is over. Outside a
 * provider (a unit test), there was no server render: hydration is over, English was the server's.
 */
export const LocaleContext = createContext<{
  initial: Locale;
  hydrated: boolean;
}>({
  initial: "en",
  hydrated: true,
});

const noSubscription = () => () => {};
const isClient = () => true;
const isServer = () => false;

/** Carries the cookie's locale from the root layout to every `useMessages`, and ends hydration. */
export function LocaleProvider({
  initial,
  children,
}: {
  initial: Locale;
  children: ReactNode;
}) {
  // False on the server and through hydration, true right after (and on any later mount).
  const hydrated = useSyncExternalStore(noSubscription, isClient, isServer);
  return (
    <LocaleContext.Provider value={{ initial, hydrated }}>
      {initial === "en" ? (
        children
      ) : (
        <AfterCatalogue locale={initial}>{children}</AfterCatalogue>
      )}
    </LocaleContext.Provider>
  );
}

/**
 * The cookie's language is rendered on the server and hydrated in it: wait for its catalogue (a chunk of its
 * own) rather than hydrate in English; the server's HTML stays on screen meanwhile. English ships with the
 * console and never waits, so an English page hydrates as it did.
 */
function AfterCatalogue({
  locale,
  children,
}: {
  locale: Locale;
  children: ReactNode;
}) {
  use<void>(loadCatalogue(locale));
  return children;
}
