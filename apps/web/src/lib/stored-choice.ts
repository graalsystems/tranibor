// SPDX-License-Identifier: Apache-2.0
"use client";

import { useCallback, useSyncExternalStore } from "react";
import { storedName } from "@/lib/stored-names";

/** Said on this page when a choice changes, so every component that reads it follows at once. */
const EVENT = "tranibor:stored-choice";

/** The choices made while the browser refuses storage (private window, blocked site data): this page only. */
const unstored = new Map<string, boolean>();

function read(key: string): boolean | null {
  try {
    const value = window.localStorage.getItem(key);
    return value === null ? null : value === "1";
  } catch {
    return unstored.get(key) ?? null;
  }
}

function subscribe(key: string, onChange: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key === key) onChange();
  };
  const onLocal = (event: Event) => {
    if ((event as CustomEvent<string>).detail === key) onChange();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(EVENT, onLocal);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(EVENT, onLocal);
  };
}

/**
 * A yes-or-no choice a viewer makes in the console, kept in this browser under `tranibor.<name>`.
 * `fallback` answers until the viewer chooses, on the server, and when the browser refuses storage
 * (the choice then holds for the current page only). The fallback may change with what the page shows:
 * a choice once made wins over it.
 */
export function useStoredChoice(
  name: string,
  fallback: boolean,
): [boolean, (value: boolean) => void] {
  const key = storedName(name);
  const stored = useSyncExternalStore(
    useCallback((onChange: () => void) => subscribe(key, onChange), [key]),
    () => read(key),
    () => null,
  );
  const set = useCallback(
    (value: boolean) => {
      unstored.set(key, value);
      try {
        window.localStorage.setItem(key, value ? "1" : "0");
      } catch {
        // Refused: `read` falls back to `unstored`.
      }
      window.dispatchEvent(new CustomEvent(EVENT, { detail: key }));
    },
    [key],
  );
  return [stored ?? fallback, set];
}
