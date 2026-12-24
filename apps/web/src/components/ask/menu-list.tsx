// SPDX-License-Identifier: Apache-2.0
"use client";

import { TriangleAlert, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { Fragment, useEffect, useId, useRef, type KeyboardEvent } from "react";
import { cn } from "@/lib/cn";

export interface MenuEntry {
  key: string;
  label: string;
  hint?: string | null;
  /** Present: the entry is a choice (`menuitemradio`) or a switch (`menuitemcheckbox`), checked or not. */
  checked?: boolean;
  toggle?: boolean;
  icon?: LucideIcon;
  /** Listed and read, never chosen. */
  disabled?: boolean;
  /** The hint is a warning: an icon and words, never colour alone. */
  warn?: boolean;
  /** A label written by others (a model's name). */
  verbatim?: boolean;
  /** A link under the entry: it cannot sit inside the button. */
  link?: { href: string; label: string };
  onSelect: () => void;
}

/**
 * The menu of the Ask box's popovers (S63-172, S63-173): the arrows, Home and End move the focus, a click, Enter or
 * Space takes the entry. One stop for Tab, the checked entry or the first, which has the focus when the menu opens.
 * Not native radios: in Chromium an arrow key on a radio checks the next one and fires its change.
 */
export function MenuList({ title, entries, note, onTab, takesFocus = true }: {
  title: string;
  entries: MenuEntry[];
  note?: string | null;
  /** A menu that is the whole popover closes on Tab. */
  onTab?: () => void;
  /** False for a second list of the same popover: the first one has the focus. */
  takesFocus?: boolean;
}) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const start = Math.max(0, entries.findIndex((entry) => entry.checked && !entry.toggle));
  const opening = useRef(start);
  const all = (selector: string) => Array.from((list.current as HTMLElement).querySelectorAll(selector)) as HTMLElement[];

  // The popover focuses its own wrapper in its effect, which runs after this one: the next frame comes after both.
  useEffect(() => {
    if (!takesFocus) return;
    const frame = requestAnimationFrame(() => all("button")[opening.current]?.focus());
    return () => cancelAnimationFrame(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Tab") onTab?.();
    const items = all('[role^="menuitem"]');
    const at = items.indexOf(document.activeElement as HTMLElement);
    const next =
      event.key === "ArrowDown" ? (at + 1) % items.length
      : event.key === "ArrowUp" ? (at <= 0 ? items.length - 1 : at - 1)
      : event.key === "Home" ? 0
      : event.key === "End" ? items.length - 1
      : null;
    if (next === null) return;
    event.preventDefault();
    items[next]?.focus();
  };

  return (
    <div ref={list} role="menu" aria-labelledby={`${id}-title`} aria-describedby={note ? `${id}-note` : undefined} tabIndex={-1} onKeyDown={move} className="focus:outline-none">
      <p id={`${id}-title`} className="px-2 pt-1 pb-1.5 text-xs font-medium text-ink-muted">
        {title}
      </p>
      {entries.map((entry, index) => {
        const key = `${id}-${entry.key}`;
        const radio = entry.checked !== undefined && !entry.toggle;
        const take = () => {
          if (!entry.disabled) entry.onSelect();
        };
        return (
          <Fragment key={entry.key}>
            <button
              type="button"
              role={radio ? "menuitemradio" : entry.toggle ? "menuitemcheckbox" : "menuitem"}
              aria-checked={entry.checked}
              aria-disabled={entry.disabled || undefined}
              aria-labelledby={key}
              aria-describedby={entry.hint ? `${key}-hint` : undefined}
              tabIndex={index === start ? 0 : -1}
              className={cn(
                "flex w-full items-start gap-2.5 rounded px-2 py-1.5 text-left hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline-none aria-disabled:opacity-60 pointer-coarse:min-h-11",
                radio && entry.checked && "bg-surface-muted",
              )}
              onClick={take}
              // The menu is opened from inside the composer's <form>: Enter is taken here and never sends.
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                event.stopPropagation();
                take();
              }}
            >
              {entry.icon ? (
                <entry.icon size={16} aria-hidden className="mt-0.5 shrink-0 text-ink-muted" />
              ) : radio || entry.toggle ? (
                <span
                  aria-hidden
                  className={cn(
                    "mt-1 grid size-3.5 shrink-0 place-items-center border",
                    radio ? "rounded-pill" : "rounded",
                    entry.checked ? "border-[var(--tranibor-accent)]" : "border-line",
                  )}
                >
                  {entry.checked && <span className={cn("size-2 bg-[var(--tranibor-accent)]", radio && "rounded-pill")} />}
                </span>
              ) : null}
              <span className="min-w-0">
                <span id={key} className="block text-sm text-ink" data-verbatim={entry.verbatim || undefined}>
                  {entry.label}
                </span>
                {entry.hint && (
                  <span id={`${key}-hint`} className={cn("block text-xs", entry.warn ? "text-warn" : "text-ink-muted")}>
                    {entry.warn && <TriangleAlert size={12} aria-hidden className="mr-1 inline align-[-1px]" />}
                    {entry.hint}
                  </span>
                )}
              </span>
            </button>
            {entry.link && (
              <Link href={entry.link.href} role="menuitem" tabIndex={-1} className="mb-1 block px-2 pl-8 text-xs underline">
                {entry.link.label}
              </Link>
            )}
          </Fragment>
        );
      })}
      {note && (
        <p id={`${id}-note`} className="mt-1 border-t border-line px-2 pt-1.5 pb-1 text-xs text-ink-muted">
          {note}
        </p>
      )}
    </div>
  );
}
