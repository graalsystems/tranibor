// SPDX-License-Identifier: Apache-2.0
import type { Effort } from "@/lib/types";

/** The reasoning-effort scale of ADR 0255, lowest first. `auto` leaves the choice to the model's provider. */
export const EFFORTS: readonly Effort[] = ["auto", "low", "medium", "high", "max"];

/** What each level means for a person choosing: words, not a provider's parameter. */
export const EFFORT_LABELS: Record<Effort, string> = {
  auto: "Auto",
  low: "Low",
  medium: "Medium",
  high: "High",
  max: "Max",
};

export const EFFORT_HINTS: Record<Effort, string> = {
  auto: "The provider decides how long it thinks.",
  low: "Quick answers, the least reasoning.",
  medium: "A balance of speed and care.",
  high: "More reasoning: slower and dearer.",
  max: "The most it offers: the slowest and the dearest.",
};

/** A value read from a spec, a conversation or a workflow, as one word of the scale (anything else: none). */
export function effortOf(value: unknown): Effort | null {
  return typeof value === "string" && (EFFORTS as readonly string[]).includes(value) ? (value as Effort) : null;
}
