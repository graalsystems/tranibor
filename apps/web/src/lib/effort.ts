// SPDX-License-Identifier: Apache-2.0
import type { MessageKey } from "@/lib/i18n";
import type { Effort } from "@/lib/types";

/** The reasoning-effort scale of ADR 0255, lowest first. `auto` leaves the choice to the model's provider. */
export const EFFORTS: readonly Effort[] = ["auto", "low", "medium", "high", "max"];

/**
 * What each level means for a person choosing: words, not a provider's parameter. Catalogue keys, so a French
 * reader sees French words (S63-90): read them with `t`.
 */
export const EFFORT_LABEL_KEYS: Record<Effort, MessageKey> = {
  auto: "effort.auto",
  low: "effort.low",
  medium: "effort.medium",
  high: "effort.high",
  max: "effort.max",
};

export const EFFORT_HINT_KEYS: Record<Effort, MessageKey> = {
  auto: "effort.autoHint",
  low: "effort.lowHint",
  medium: "effort.mediumHint",
  high: "effort.highHint",
  max: "effort.maxHint",
};

/** A value read from a spec, a conversation or a workflow, as one word of the scale (anything else: none). */
export function effortOf(value: unknown): Effort | null {
  return typeof value === "string" && (EFFORTS as readonly string[]).includes(value) ? (value as Effort) : null;
}
