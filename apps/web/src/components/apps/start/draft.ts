// SPDX-License-Identifier: Apache-2.0
/**
 * What a `start` block keeps in this tab (S112-32), so that a phone that reloads the page loses nothing: the
 * values, the uploads the platform holds, and the key of the gesture, without which a second send after a
 * reload would start a second piece of work.
 */
import type { AppFieldValues } from "../fields";

export type DraftPhoto = {
  name: string;
  thumb: string | null;
  /** Absent while the photo had not arrived. */
  id?: string;
  expires_at?: string;
};
export type Draft = { key: string; values: AppFieldValues; photos: DraftPhoto[] };

export function readDraft(name: string): Draft | null {
  try {
    const read = JSON.parse(window.sessionStorage.getItem(name) ?? "null") as Draft | null;
    return read && typeof read.key === "string" && Array.isArray(read.photos) && read.values
      ? read
      : null;
  } catch {
    return null;
  }
}

/** Null removes it. A storage that refuses, full or closed, costs the draft and nothing else. */
export function writeDraft(name: string, draft: Draft | null): void {
  try {
    if (draft) window.sessionStorage.setItem(name, JSON.stringify(draft));
    else window.sessionStorage.removeItem(name);
  } catch {
    // Nothing to say: the form itself still holds what was typed.
  }
}

/** A key for one gesture. `randomUUID` needs a secure origin, `getRandomValues` does not. */
export const newKey = (): string =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
