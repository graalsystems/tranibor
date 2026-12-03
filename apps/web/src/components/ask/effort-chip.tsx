// SPDX-License-Identifier: Apache-2.0
"use client";

import { ChevronDown, Gauge } from "lucide-react";
import { useId } from "react";
import { Popover } from "@/components/popover";
import { EFFORTS } from "@/lib/effort";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { Effort } from "@/lib/types";

/**
 * The reasoning effort of a discussion as a compact chip in the composer (S63-91, ADR 0255), in place of the
 * labelled select row: the chip says the current level, a click opens the levels in plain words. The empty
 * choice ("Default") leaves it to the assistant. `onChange` gets null for it. Enter on a level chooses it and never
 * sends the message being written in the box around the chip.
 */
export function EffortChip({
  value,
  onChange,
  disabled = false,
}: {
  value: Effort | null;
  onChange: (value: Effort | null) => void;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const id = useId();
  const level = value ? t(`ask.effortLevel.${value}`) : t("ask.effortAgents");
  const options: Array<{ value: Effort | null; label: string; hint: string }> = [
    { value: null, label: t("ask.effortAgents"), hint: t("ask.effortDefaultHint") },
    ...EFFORTS.map((e) => ({ value: e, label: t(`ask.effortLevel.${e}`), hint: t(`ask.effortHint.${e}`) })),
  ];
  return (
    <Popover
      label={t("ask.effort")}
      placement="above"
      className="w-72 p-1.5"
      trigger={
        <button
          type="button"
          disabled={disabled}
          aria-label={t("ask.effortChip", { level })}
          title={t("ask.effortChip", { level })}
          data-testid="effort-chip"
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-pill px-2.5 text-xs font-medium text-ink-muted transition-colors",
            "hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:h-10",
          )}
        >
          <Gauge size={14} aria-hidden />
          <span>{level}</span>
          <ChevronDown size={12} aria-hidden />
        </button>
      }
    >
      {(close) => (
        <fieldset>
          <legend className="px-2 pt-1 pb-1.5 text-xs font-medium text-ink-muted">{t("ask.effort")}</legend>
          {options.map((option) => {
            const checked = option.value === value;
            const key = option.value ?? "default";
            return (
              <div
                key={key}
                className={cn(
                  "flex items-start gap-2.5 rounded px-2 py-1.5 hover:bg-surface-muted has-[:focus-visible]:bg-surface-muted",
                  checked && "bg-surface-muted",
                )}
              >
                <input
                  id={`${id}-${key}`}
                  type="radio"
                  name={`${id}-effort`}
                  aria-describedby={`${id}-${key}-hint`}
                  className="mt-1 accent-[var(--tranibor-accent)]"
                  checked={checked}
                  onChange={() => {
                    onChange(option.value);
                    close();
                  }}
                  // The chip sits inside the composer's <form>: Enter on a radio would submit the message being
                  // written (implicit submission). Enter chooses the level instead, as a click does.
                  onKeyDown={(event) => {
                    if (event.key !== "Enter") return;
                    event.preventDefault();
                    event.stopPropagation();
                    if (!checked) onChange(option.value);
                    close();
                  }}
                />
                <span className="min-w-0">
                  <label htmlFor={`${id}-${key}`} className="block cursor-pointer text-sm text-ink">
                    {option.label}
                  </label>
                  <span id={`${id}-${key}-hint`} className="block text-xs text-ink-muted">
                    {option.hint}
                  </span>
                </span>
              </div>
            );
          })}
        </fieldset>
      )}
    </Popover>
  );
}
