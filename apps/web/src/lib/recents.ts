// SPDX-License-Identifier: Apache-2.0
/**
 * The resources a person opened lately, kept in their browser (no recents endpoint exists in the API).
 *
 * One list per person AND organisation (`tranibor.recents.<person>.<org>`): a shared browser, or a person in
 * two organisations, never sees another list. Most recent first, one entry per address, at most `STORED_MAX`
 * kept. A storage that refuses (private browsing, quota) or holds something unreadable is an empty list, never
 * an error: this is a convenience, not a record.
 */

import { storedName } from "./stored-names";

export type RecentKind = "project" | "agent" | "skill" | "knowledge" | "assistant";

export const RECENT_KINDS: readonly RecentKind[] = ["project", "agent", "skill", "knowledge", "assistant"];

export interface Recent {
  kind: RecentKind;
  /** The page's address: also the identity of the entry. */
  href: string;
  /** The display name, as the page showed it. */
  name: string;
  /**
   * When it was last opened (ISO 8601), for the home's "Pick up where you left off", which merges these with the
   * person's discussions by time (OR-1205-02). Absent on an entry written before; such an entry sorts as old.
   */
  at?: string;
}

/** A revisit of the first entry within this long does not write again (a page that mounts twice, a re-render). */
export const REVISIT_QUIET_MS = 60_000;

/** What is kept per person and organisation. */
export const STORED_MAX = 20;

/** What the sidebar lists: three, so the navigation fits without scrolling (owner review of 2026-12-22). */
export const SHOWN_MAX = 3;

/** Fired in THIS tab after a write: `storage` only warns the others. */
export const RECENTS_EVENT = "tranibor:recents";

export interface RecentsScope {
  person: string;
  org: string;
}

export function recentsKey({ person, org }: RecentsScope): string {
  return storedName(`recents.${person}.${org}`);
}

function isRecent(value: unknown): value is Recent {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.href === "string" &&
    v.href.startsWith("/") &&
    !v.href.startsWith("//") &&
    typeof v.name === "string" &&
    v.name !== "" &&
    RECENT_KINDS.includes(v.kind as RecentKind)
  );
}

/** The stored list, most recent first; empty when absent, unreadable or the storage refuses. */
export function readRecents(scope: RecentsScope, limit: number = STORED_MAX): Recent[] {
  try {
    const raw = window.localStorage.getItem(recentsKey(scope));
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(isRecent)
      .map(({ kind, href, name, at }) => (typeof at === "string" ? { kind, href, name, at } : { kind, href, name }))
      .slice(0, limit);
  } catch {
    return [];
  }
}

/** Puts `item` first, drops its earlier entry, keeps `STORED_MAX`. Returns the new list (unchanged if the write fails). */
export function recordRecent(scope: RecentsScope, item: Recent): Recent[] {
  const entry: Recent = { kind: item.kind, href: item.href, name: item.name, at: item.at ?? new Date().toISOString() };
  const current = readRecents(scope);
  if (!isRecent(entry)) return current;
  const first = current[0];
  const fresh = first?.at !== undefined && Date.parse(entry.at!) - Date.parse(first.at) < REVISIT_QUIET_MS;
  if (first && first.href === entry.href && first.name === entry.name && first.kind === entry.kind && fresh) return current;
  const next = [entry, ...current.filter((r) => r.href !== entry.href)].slice(0, STORED_MAX);
  try {
    window.localStorage.setItem(recentsKey(scope), JSON.stringify(next));
    window.dispatchEvent(new Event(RECENTS_EVENT));
  } catch {
    return current;
  }
  return next;
}
