// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A menu of actions behind one small button (S63-90), the WAI-ARIA menu button: the trigger carries
 * `aria-haspopup="menu"` and `aria-expanded`; opening puts the focus on the first item; ArrowUp/ArrowDown move
 * (wrapping), Home/End jump; Escape and a click outside close it and give the focus back to the trigger; Tab
 * closes it and goes on. Choosing an item closes the menu, gives the focus back, then runs the item: an item that
 * moves the focus (a rename field) keeps it.
 *
 * The panel is not drawn inside the trigger's box: a row's wrapper makes its own stacking context (a z-index, a
 * translate, an opacity), so the rows below would paint over it, and a list that scrolls would cut it off. It goes
 * to the nearest open `<dialog>` (a drawer's top layer must still hold it, and the page behind a modal is inert)
 * or to `<body>`, fixed to the screen at the trigger's corner, and it opens upwards when there is less room below
 * than it needs.
 */

import type { LucideIcon } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/cn";

export interface MenuItem {
  key: string;
  label: string;
  icon?: LucideIcon;
  /** A gesture that destroys: said in red. */
  danger?: boolean;
  onSelect: () => void;
}

/** The gap between the trigger and the panel, and the panel's least distance to the screen's edges, in px. */
const GAP = 4;
const MARGIN = 8;

/**
 * Where the panel goes, in viewport px: under the trigger, its right edge on the trigger's; above it when the room
 * below is short and the room above is larger; never past the screen's edges.
 */
export function placeMenu(
  trigger: { top: number; bottom: number; right: number },
  panel: { width: number; height: number },
  screen: { width: number; height: number },
): { top: number; left: number } {
  const below = screen.height - trigger.bottom - GAP - MARGIN;
  const above = trigger.top - GAP - MARGIN;
  const up = panel.height > below && above > below;
  const top = up ? trigger.top - GAP - panel.height : trigger.bottom + GAP;
  const left = trigger.right - panel.width;
  return {
    top: Math.max(MARGIN, Math.min(top, screen.height - panel.height - MARGIN)),
    left: Math.max(MARGIN, Math.min(left, screen.width - panel.width - MARGIN)),
  };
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
  // Where the panel is drawn: the trigger's open <dialog>, or <body>; known once the menu opens (never on the server).
  const [host, setHost] = useState<HTMLElement | null>(null);

  const entries = () => Array.from(list.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);

  function show() {
    setHost(trigger.current?.closest<HTMLElement>("dialog[open]") ?? document.body);
    setOpen(true);
  }

  useLayoutEffect(() => {
    const panel = list.current;
    const button = trigger.current;
    if (!open || !panel || !button) return;
    const place = () => {
      const at = button.getBoundingClientRect();
      const want = placeMenu(at, { width: panel.offsetWidth, height: panel.offsetHeight }, { width: window.innerWidth, height: window.innerHeight });
      panel.style.top = `${want.top}px`;
      panel.style.left = `${want.left}px`;
      // A host that is a containing block for fixed boxes (a transform, a filter) shifts the panel: take it back.
      const got = panel.getBoundingClientRect();
      if (got.top !== want.top || got.left !== want.left) {
        panel.style.top = `${2 * want.top - got.top}px`;
        panel.style.left = `${2 * want.left - got.left}px`;
      }
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, host]);

  useEffect(() => {
    if (!open) return;
    entries()[0]?.focus();
    const onPointer = (event: MouseEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (root.current?.contains(target) || list.current?.contains(target)) return;
      setOpen(false);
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
    } else if (event.key === "Tab") {
      // The panel lives elsewhere in the page: back on the trigger first, so that Tab goes on from there.
      close();
    }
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
        onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            show();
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
      {open &&
        host &&
        createPortal(
          <div
            ref={list}
            id={id}
            role="menu"
            aria-label={label}
            tabIndex={-1}
            onKeyDown={onListKey}
              className="raised fixed top-0 left-0 z-50 m-0 min-w-44 rounded-md border border-line p-1 text-ink shadow-lg"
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
          </div>,
          host,
        )}
    </span>
  );
}
