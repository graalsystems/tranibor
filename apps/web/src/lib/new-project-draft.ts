// SPDX-License-Identifier: Apache-2.0
/**
 * What the creation form holds while the person installs the Tranibor App: GitHub takes over the tab and sends
 * it back here with `?github=<outcome>`. Kept in the tab only, given back once, and only on that return. The
 * tracker's settings are left out: they may hold a secret.
 */
const KEY = "tranibor:new-project";

export function keepDraft(draft: unknown): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(draft));
  } catch {
    // Storage refused (a private window): the form is typed again.
  }
}

/** The draft kept before GitHub, or null when this is not a return from it. */
export function takeDraft<T>(): T | null {
  if (!new URLSearchParams(window.location.search).has("github")) return null;
  try {
    const kept = window.sessionStorage.getItem(KEY);
    window.sessionStorage.removeItem(KEY);
    return kept ? (JSON.parse(kept) as T) : null;
  } catch {
    return null;
  }
}
