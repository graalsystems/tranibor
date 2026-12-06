// SPDX-License-Identifier: Apache-2.0
"use client";

import { Select } from "@/components/ui";
import { cn } from "@/lib/cn";
import { EFFORT_HINT_KEYS, EFFORT_LABEL_KEYS, EFFORTS, effortOf } from "@/lib/effort";
import { useMessages } from "@/lib/i18n";
import type { Effort } from "@/lib/types";

/**
 * The reasoning effort of ADR 0255: Auto, Low, Medium, High, Max. `inherit` names what the empty choice
 * means where there is one (a step follows its agent version, a conversation its agent): without it the
 * choice is only the five levels. `onChange` gets null for the empty choice. The levels and their hints are
 * read from the catalogues, in the reader's language.
 */
export function EffortSelect({
  value,
  onChange,
  inherit,
  label,
  id,
  disabled,
  compact,
}: {
  value: Effort | null | undefined;
  onChange: (value: Effort | null) => void;
  inherit?: string;
  label?: string;
  id?: string;
  disabled?: boolean;
  /** As wide as its words, not as its container: a chip in a toolbar, where a fixed width cut the French default. */
  compact?: boolean;
}) {
  const { t } = useMessages();
  const shown = effortOf(value);
  return (
    <Select
      id={id}
      aria-label={id ? undefined : (label ?? t("ask.effort"))}
      value={shown ?? (inherit ? "" : "auto")}
      disabled={disabled}
      className={cn(compact && "w-auto shrink-0")}
      title={shown ? t(EFFORT_HINT_KEYS[shown]) : undefined}
      onChange={(event) => onChange(effortOf(event.target.value))}
    >
      {inherit && <option value="">{inherit}</option>}
      {EFFORTS.map((level) => (
        <option key={level} value={level} title={t(EFFORT_HINT_KEYS[level])}>
          {t(EFFORT_LABEL_KEYS[level])}
        </option>
      ))}
    </Select>
  );
}
