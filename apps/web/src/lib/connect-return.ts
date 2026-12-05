// SPDX-License-Identifier: Apache-2.0
/**
 * Where a person goes back to after connecting her account (S63-67). The connection runs through the
 * source's consent page and the API's callback, which lands on `/me/connected-accounts?connected=...`; the
 * discussion that asked for it is remembered here, in this browser only, and the landing page returns to it.
 * Only a path of this console is ever kept (never an address, never `//host`), and it expires with the
 * consent handshake's own window, so an abandoned connection cannot send a later one somewhere.
 */
import { storedName } from "./stored-names";

export const RETURN_KEY = storedName("connect-return");
/** The consent handshake lasts 10 minutes (API `HANDSHAKE_S`); the memory of where to return does not outlive it. */
export const RETURN_TTL_MS = 15 * 60 * 1000;

/** `path` when it is a path of this console (`/ask/abc?x=1`), else `null`. */
export function safeReturn(path: string | null | undefined): string | null {
  if (!path || !path.startsWith("/") || path.startsWith("//") || path.includes("\\")) return null;
  if (/[\u0000-\u001f]/.test(path)) return null;
  return path;
}

/** Remembers where to return to (or forgets, when there is nothing safe to remember). */
export function rememberReturn(path: string | null | undefined, now: number = Date.now()): void {
  try {
    const safe = safeReturn(path);
    if (safe) window.sessionStorage.setItem(RETURN_KEY, JSON.stringify({ path: safe, at: now }));
    else window.sessionStorage.removeItem(RETURN_KEY);
  } catch {
    // A refused storage: the person lands on her accounts page, which is the fallback.
  }
}

/** The remembered path, once: read, then forgotten. `null` when none, expired or unsafe. */
export function takeReturn(now: number = Date.now()): string | null {
  try {
    const raw = window.sessionStorage.getItem(RETURN_KEY);
    window.sessionStorage.removeItem(RETURN_KEY);
    if (!raw) return null;
    const kept = JSON.parse(raw) as { path?: unknown; at?: unknown };
    if (typeof kept.at !== "number" || now - kept.at > RETURN_TTL_MS) return null;
    return safeReturn(typeof kept.path === "string" ? kept.path : null);
  } catch {
    return null;
  }
}

/** A connect link that comes back to `returnTo` (the page's own path) when the connection is done. */
export function connectHref(href: string, returnTo: string | null | undefined): string {
  const safe = safeReturn(returnTo);
  return safe ? `${href}${href.includes("?") ? "&" : "?"}return=${encodeURIComponent(safe)}` : href;
}
