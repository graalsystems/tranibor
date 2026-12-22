// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSession } from "@/lib/session";

/**
 * Whether the current organisation lets people open code sessions (ADR 0344): its `code_sessions` setting is
 * `on`. `known` is false until the organisations are read, so that a page says nothing before it knows.
 */
export function useCodeSessionsSetting(): { on: boolean; known: boolean } {
  // Outside a session provider (a page rendered alone) nothing is known: the setting is read as off.
  let session: ReturnType<typeof useSession> | undefined;
  try {
    // eslint-disable-next-line react-hooks/rules-of-hooks -- one context read, thrown or not, in the same order
    session = useSession();
  } catch {
    session = undefined;
  }
  const current = (session?.orgs ?? []).find((o) => o.slug === session?.org);
  return { on: current?.code_sessions === "on", known: current !== undefined };
}

/**
 * The command that takes a work item over in the person's own coding CLI. A key with a `#`, a `/` or a space
 * (`acme/sandbox#34`) is quoted, so that a shell does not cut it.
 */
export function itemCommand(key: string): string {
  return /^[A-Za-z0-9._:-]+$/.test(key)
    ? `tranibor code --item ${key}`
    : `tranibor code --item '${key.replace(/'/g, `'\\''`)}'`;
}
