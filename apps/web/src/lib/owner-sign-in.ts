// SPDX-License-Identifier: Apache-2.0
/**
 * What the owner's sign-in page reads from its address (ADR 0242 §4): the ticket in the fragment, and where to
 * go once signed in.
 */

/**
 * What a step-up names on the loopback door: a new owner ticket (`freshness.OWNER_REAUTH` in the API). It is a
 * command run on the computer, not a page: there is nowhere to send the browser, so the caller says it.
 */
export const OWNER_REAUTH = "tranibor local open";

/** A 401 `step_up_required` answered by a new owner ticket, on the loopback door (ADR 0242 §4). */
export function asksForOwnerTicket(problem: { errors?: unknown[] }): boolean {
  const first = (problem.errors ?? [])[0] as { error?: string; reauth?: string } | undefined;
  return first?.error === "step_up_required" && first.reauth === OWNER_REAUTH;
}

/** A compact JWS: three base64url parts. */
const COMPACT_JWS = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;

/** The ticket the fragment carries (`#<ticket>`, as `tranibor local open` writes it), or `""`. */
export function ticketIn(hash: string): string {
  const value = hash.startsWith("#") ? hash.slice(1) : hash;
  return COMPACT_JWS.test(value) ? value : "";
}

/**
 * Where to go once signed in: `next`, when it is a page of the console, else the home page.
 *
 * `next` is resolved as the browser resolves it, then judged by the origin it lands on. Its text alone says
 * too little: the URL parser strips a tab, a line feed and a carriage return, so `/%09/evil` passes a "one
 * leading slash" test and then resolves to `//evil`, another host. What is returned is the target's path,
 * query and fragment, kept only when they resolve to this origin again: `/.//evil` lands here on the path
 * `//evil`, which names a host once the page resolves it.
 */
export function nextPath(search: string, origin: string = window.location.origin): string {
  const next = new URLSearchParams(search).get("next");
  if (!next) return "/";
  let target: URL;
  try {
    target = new URL(next, origin);
  } catch {
    return "/";
  }
  if (target.origin !== origin) return "/";
  const path = target.pathname + target.search + target.hash;
  return new URL(path, origin).origin === origin ? path : "/";
}
