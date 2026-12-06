// SPDX-License-Identifier: Apache-2.0
import type { Responsible } from "@/lib/types";

/** Whose work items the board shows (ADR 0247 §11): all of them, the caller's own, or the ones nobody holds. */
export type Holder = "all" | "mine" | "unheld";

/** The board's `?holder=` choice: anything but `mine` and `unheld` is All. */
export function holderOf(value: string | null): Holder {
  return value === "mine" || value === "unheld" ? value : "all";
}

/** The holder's name as a person reads it: the display name, else the address, else their id. */
export function holderName(holder: Responsible): string {
  return holder.display_name || holder.email || holder.user_id;
}
