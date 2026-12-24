// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { useSession } from "@/lib/session";
import { readRecents, recentsKey, recordRecent, RECENTS_EVENT, SHOWN_MAX, type Recent, type RecentKind } from "./recents";

/** The session, or none outside its provider: recording and listing are conveniences and must never break a page. */
export function useSessionIfAny(): ReturnType<typeof useSession> | null {
  try {
    return useSession();
  } catch {
    return null;
  }
}

/**
 * Records that the person opened a resource, once its name is loaded (`name` undefined: nothing yet).
 * Call it from the resource's page or layout.
 */
export function useRecordVisit(kind: RecentKind, href: string, name: string | undefined): void {
  const session = useSessionIfAny();
  const me = session?.me;
  const org = session?.org;
  const person = me?.id;
  useEffect(() => {
    if (!person || !org || !name) return;
    recordRecent({ person, org }, { kind, href, name });
  }, [person, org, kind, href, name]);
}

/** The person's most recent resources in this organisation; follows writes made in this tab and in others. */
export function useRecents(limit: number = SHOWN_MAX): Recent[] {
  const session = useSessionIfAny();
  const me = session?.me;
  const org = session?.org;
  const person = me?.id;
  // The snapshot is the raw stored string (a primitive, so stable between reads); the list is parsed from it.
  const raw = useSyncExternalStore(
    subscribe,
    () => {
      if (!person || !org) return "";
      try {
        return window.localStorage.getItem(recentsKey({ person, org })) ?? "";
      } catch {
        return "";
      }
    },
    () => "",
  );
  // `raw` changing is what makes the stored list new.
  return useMemo(() => (person && org && raw ? readRecents({ person, org }, limit) : []), [raw, person, org, limit]);
}

function subscribe(notify: () => void): () => void {
  window.addEventListener(RECENTS_EVENT, notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener(RECENTS_EVENT, notify);
    window.removeEventListener("storage", notify);
  };
}
