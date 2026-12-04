// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A menu of actions behind one small button (S63-90), the WAI-ARIA menu button: the trigger carries
 * `aria-haspopup="menu"` and `aria-expanded`; opening puts the focus on the first item; ArrowUp/ArrowDown move
 * (wrapping), Home/End jump; Escape and a click outside close it and give the focus back to the trigger; Tab
 * closes it and goes on. Choosing an item closes the menu, gives the focus back, then runs the item: an item that
 * moves the focus (a rename field) keeps it.
 */

import type { LucideIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { cn } from "@/lib/cn";

export interface MenuItem {
  key: string;
  label: string;
  icon?: LucideIcon;
  /** A gesture that destroys: said in red. */
  danger?: boolean;
  onSelect: () => void;
}

export function Menu({
  label,
  icon: Icon,
  items,
  className,
  triggerClassName,
}: {
  /** The trigger's accessible name and tooltip: "More actions for <title>". */
  label: string;
  icon: LucideIcon;
  items: MenuItem[];
  className?: string;
  triggerClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const id = useId();

  const entries = () => Array.from(list.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);

  useEffect(() => {
    if (!open) return;
    entries()[0]?.focus();
    const onPointer = (event: MouseEvent) => {
      if (root.current && event.target instanceof Node && !root.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    return () => document.removeEventListener("mousedown", onPointer);
  }, [open]);

  function close(refocus = true) {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  }

  function onListKey(event: KeyboardEvent<HTMLDivElement>) {
    const all = entries();
    const at = all.indexOf(document.activeElement as HTMLElement);
    const move = (to: number) => {
      event.preventDefault();
      all[(to + all.length) % all.length]?.focus();
    };
    if (event.key === "ArrowDown") move(at + 1);
    else if (event.key === "ArrowUp") move(at - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(all.length - 1);
    else if (event.key === "Escape") {
      // A panel or dialog around the menu does not close with it.
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === "Tab") close(false);
  }

  return (
    <span ref={root} className={cn("relative inline-flex", className)}>
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className={cn(
          "inline-flex size-7 items-center justify-center rounded text-ink-muted transition-colors hover:bg-surface-sunken hover:text-ink pointer-coarse:size-11",
          "focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus",
          triggerClassName,
        )}
      >
        <Icon size={16} aria-hidden />
      </button>
      {open && (
        <div
          ref={list}
          id={id}
          role="menu"
          aria-label={label}
          tabIndex={-1}
          onKeyDown={onListKey}
          className="raised absolute right-0 top-full z-40 mt-1 min-w-44 rounded-md border border-line p-1 text-ink shadow-lg"
        >
          {items.map((item) => {
            const ItemIcon = item.icon;
            return (
              <button
                key={item.key}
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => {
                  close();
                  item.onSelect();
                }}
                className={cn(
                  "flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-[13px] outline-none hover:bg-surface-muted focus:bg-surface-muted pointer-coarse:min-h-11",
                  item.danger ? "text-failed-ink" : "text-ink",
                )}
              >
                {ItemIcon && <ItemIcon size={14} aria-hidden className="shrink-0" />}
                {item.label}
              </button>
            );
          })}
        </div>
      )}
    </span>
  );
}
