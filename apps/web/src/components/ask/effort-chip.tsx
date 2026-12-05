// SPDX-License-Identifier: Apache-2.0
"use client";

import { ChevronDown, Gauge } from "lucide-react";
import { useId, useRef, type KeyboardEvent } from "react";
import { Popover } from "@/components/popover";
import { EFFORTS } from "@/lib/effort";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { Effort } from "@/lib/types";

interface Level {
  value: Effort | null;
  label: string;
  hint: string;
}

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
  const level = value ? t(`ask.effortLevel.${value}`) : t("ask.effortAgents");
  const options: Level[] = [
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
          {/* One line: the French default level wrapped to two in a crowded row (S63-92). */}
          <span className="whitespace-nowrap">{level}</span>
          <ChevronDown size={12} aria-hidden />
        </button>
      }
    >
      {(close) => (
        <EffortLevels
          title={t("ask.effort")}
          value={value}
          options={options}
          onChoose={(choice) => {
            if (choice !== value) onChange(choice);
            close();
          }}
        />
      )}
    </Popover>
  );
}

/**
 * The levels as a menu of `menuitemradio`, not native radios: in Chromium an arrow key on a radio checks the next
 * one and fires its change, so each arrow press would save a level and close the popover. Here the arrows (and
 * Home, End) only move the focus; a click, Enter or Space chooses the focused level, saves it and closes.
 */
function EffortLevels({
  title,
  value,
  options,
  onChoose,
}: {
  title: string;
  value: Effort | null;
  options: Level[];
  onChoose: (value: Effort | null) => void;
}) {
  const id = useId();
  const items = useRef<Array<HTMLButtonElement | null>>([]);

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = options.length - 1;
    const at = items.current.findIndex((item) => item === document.activeElement);
    const next =
      event.key === "ArrowDown" ? (at < 0 || at === last ? 0 : at + 1)
      : event.key === "ArrowUp" ? (at <= 0 ? last : at - 1)
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (next === null) return;
    event.preventDefault();
    items.current[next]?.focus();
  };

  return (
    <div role="menu" aria-labelledby={`${id}-title`} tabIndex={-1} onKeyDown={move} className="focus:outline-none">
      <p id={`${id}-title`} className="px-2 pt-1 pb-1.5 text-xs font-medium text-ink-muted">
        {title}
      </p>
      {options.map((option, index) => {
        const checked = option.value === value;
        const key = option.value ?? "default";
        return (
          <button
            key={key}
            ref={(element) => {
              items.current[index] = element;
            }}
            type="button"
            role="menuitemradio"
            aria-checked={checked}
            aria-labelledby={`${id}-${key}`}
            aria-describedby={`${id}-${key}-hint`}
            // One stop for Tab: the level in force (S63-91); the arrows reach the others.
            tabIndex={checked ? 0 : -1}
            className={cn(
              "flex w-full items-start gap-2.5 rounded px-2 py-1.5 text-left hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline-none",
              checked && "bg-surface-muted",
            )}
            onClick={() => onChoose(option.value)}
            // The chip sits inside the composer's <form>: Enter is taken here, so it chooses the level and never
            // reaches the form (which would send the message being written).
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              event.stopPropagation();
              onChoose(option.value);
            }}
          >
            <span
              aria-hidden
              className={cn(
                "mt-1 grid size-3.5 shrink-0 place-items-center rounded-pill border",
                checked ? "border-[var(--tranibor-accent)]" : "border-line",
              )}
            >
              {checked && <span className="size-2 rounded-pill bg-[var(--tranibor-accent)]" />}
            </span>
            <span className="min-w-0">
              <span id={`${id}-${key}`} className="block text-sm text-ink">
                {option.label}
              </span>
              <span id={`${id}-${key}-hint`} className="block text-xs text-ink-muted">
                {option.hint}
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
