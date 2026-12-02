// SPDX-License-Identifier: Apache-2.0
"use client";

import { Select } from "@/components/ui";
import { EFFORT_HINTS, EFFORT_LABELS, EFFORTS, effortOf } from "@/lib/effort";
import type { Effort } from "@/lib/types";

/**
 * The reasoning effort of ADR 0255: Auto, Low, Medium, High, Max. `inherit` names what the empty choice
 * means where there is one (a step follows its agent version, a conversation its agent): without it the
 * choice is only the five levels. `onChange` gets null for the empty choice.
 */
export function EffortSelect({
  value,
  onChange,
  inherit,
  label = "Reasoning effort",
  id,
  disabled,
}: {
  value: Effort | null | undefined;
  onChange: (value: Effort | null) => void;
  inherit?: string;
  label?: string;
  id?: string;
  disabled?: boolean;
}) {
  const shown = effortOf(value);
  return (
    <Select
      id={id}
      aria-label={id ? undefined : label}
      value={shown ?? (inherit ? "" : "auto")}
      disabled={disabled}
      title={shown ? EFFORT_HINTS[shown] : undefined}
      onChange={(event) => onChange(effortOf(event.target.value))}
    >
      {inherit && <option value="">{inherit}</option>}
      {EFFORTS.map((level) => (
        <option key={level} value={level} title={EFFORT_HINTS[level]}>
          {EFFORT_LABELS[level]}
        </option>
      ))}
    </Select>
  );
}
