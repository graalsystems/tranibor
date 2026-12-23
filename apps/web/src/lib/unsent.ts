// SPDX-License-Identifier: Apache-2.0
import { storedName } from "./stored-names";

/**
 * What a person typed in an Ask box (the home's, a discussion's) and has not sent, kept for the tab: a page a model wrote can send the
 * console back in its history (S95-15, ADR 0301, finding 4), and a reload does it too. Signing out forgets it.
 */
const PREFIX = storedName("unsent.");

/** The storage, or nothing where the browser refuses it: the text is then lost with its page, as it was before. */
function held<T>(read: (storage: Storage) => T): T | undefined {
  try {
    return read(window.sessionStorage);
  } catch {
    return undefined;
  }
}

export const unsent = (key: string): string => held((storage) => storage.getItem(PREFIX + key)) ?? "";

export function keepUnsent(key: string, text: string): void {
  held((storage) => (text ? storage.setItem(PREFIX + key, text) : storage.removeItem(PREFIX + key)));
}

export function forgetUnsent(): void {
  held((storage) => {
    for (const key of Object.keys(storage)) if (key.startsWith(PREFIX)) storage.removeItem(key);
  });
}
