// SPDX-License-Identifier: Apache-2.0
import { useSyncExternalStore } from "react";

/**
 * The proposals a card on the page is asking the person about (ADR 0353), so that the discussion does not list them a
 * second time. Kept in memory alone: after a reload the card no longer waits, and the discussion lists them.
 */
let held: ReadonlySet<string> = new Set();
const readers = new Set<() => void>();

function change(next: Set<string>): void {
  held = next;
  readers.forEach((read) => read());
}

export function hold(action: string): () => void {
  change(new Set([...held, action]));
  return () => change(new Set([...held].filter((each) => each !== action)));
}

const subscribe = (read: () => void) => {
  readers.add(read);
  return () => void readers.delete(read);
};
const NONE: ReadonlySet<string> = new Set();

export function useHeldActions(): ReadonlySet<string> {
  return useSyncExternalStore(subscribe, () => held, () => NONE);
}
