// SPDX-License-Identifier: Apache-2.0
import type { Responsible } from "@/lib/types";

/** Whose work items the board shows (ADR 0247 §11): all of them, the caller's own, or the ones nobody took yet. */
export type Holder = "all" | "mine" | "unheld";

/** The board's `?holder=` choice: anything but `mine` and `unheld` is All. */
export function holderOf(value: string | null): Holder {
  return value === "mine" || value === "unheld" ? value : "all";
}

/** Named by the project's rule and not accepted yet (ADR 0403): the work item is still free to take. */
export function isByDefault(holder: Responsible | null | undefined): boolean {
  return holder?.source === "default" && holder.state === "offered";
}

/** The holder's name as a person reads it: the display name, else the address, else their id. */
export function holderName(holder: Responsible): string {
  return holder.display_name || holder.email || holder.user_id;
}
