// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A popover anchored to its trigger (S63-53): a click opens and closes it, Escape and a click outside close it,
 * the trigger carries `aria-expanded` and `aria-controls`, the focus moves into the content on open and returns
 * to the trigger on close. Not modal: nothing else on the page is made inert. Content that navigates (a list of
 * links) takes `children` as a function of `close`, and calls it when an entry is chosen: the popover lives in
 * the layout, which a client navigation keeps, so it would otherwise stay open over the page it led to.
 *
 * The content is portaled to `document.body` and `position: fixed`, placed from the trigger's bounding box: below
 * (or above, with `placement="above"`) and left-aligned by default, flipped to the other side when there is no
 * room, clamped inside the viewport (never wider than it: S63-91b). A scroll container
 * around the trigger (the Ask column) therefore never clips it, and it stacks above the side panels. It is re-placed on scroll (capture) and resize while open.
 * Above its trigger it must also clear the console's sticky top bar (S63-92: the model menu of the home's box, in
 * the middle of the page, opened over the top bar, its title and its default choice hidden), else it opens below.
 */

import { useDismiss } from "@/lib/use-dismiss";
import { cloneElement, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactElement, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** The room kept between an open popover and the screen's edges, in px. */
const EDGE = 8;

/**
 * How far to shift a popover sideways so that it stays on the screen: it opens at its trigger's start, and a
 * trigger far along a narrow screen (the effort chip after the Research switch, at 390 px) would push a 288 px
 * menu past the right edge, cut its words and let the page scroll sideways (S63-91b). Negative is to the left.
 */
export function shiftIntoView(left: number, right: number, width: number): number {
  let dx = 0;
  if (right > width - EDGE) dx = width - EDGE - right;
  if (left + dx < EDGE) dx = EDGE - left;
  return dx;
}

const GAP = 4;

/** The highest a popover may reach: under the console's sticky top bar when there is one, and off the screen's edge. */
function topBound(): number {
  const bar = document.querySelector("[data-top-bar]")?.getBoundingClientRect();
  return Math.max(EDGE, bar && bar.height > 0 ? bar.bottom + EDGE : 0);
}

export function Popover({
  trigger,
  children,
  label,
  className,
  rootClassName,
  placement = "below",
}: {
  /** The button that opens it; it receives `aria-expanded`, `aria-controls`, `aria-haspopup` and the click. */
  trigger: ReactElement<Record<string, unknown>>;
  /** The content; a function receives `close`, for a choice that closes the popover once made. */
  children: ReactNode | ((close: () => void) => ReactNode);
  /** The accessible name of the content. */
  label: string;
  className?: string;
  /** Added to the wrapper around the trigger: `min-w-0` lets a trigger that truncates shrink in a flex row. */
  rootClassName?: string;
  /** Where the content opens: under the trigger, or above it (a control at the bottom of the screen) at its start. */
  placement?: "below" | "above";
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLSpanElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const id = useId();

  const close = useCallback(() => setOpen(false), []);
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null);
  useDismiss(open, rootRef, close, contentRef);

  const place = useCallback(() => {
    const trigger = rootRef.current?.getBoundingClientRect();
    const content = contentRef.current?.getBoundingClientRect();
    if (!trigger || !content) return;
    // The layout viewport without its scrollbar; jsdom has no layout and says 0.
    const width = document.documentElement.clientWidth || window.innerWidth;
    const left = trigger.left + shiftIntoView(trigger.left, trigger.left + content.width, width);
    const below = trigger.bottom + GAP;
    const fitsBelow = below + content.height <= window.innerHeight - EDGE;
    const above = trigger.top - GAP - content.height;
    const fitsAbove = above >= topBound();
    const top = (placement === "above" ? !fitsAbove : fitsBelow || !fitsAbove) ? below : above;
    setPosition((previous) => (previous && previous.left === left && previous.top === top ? previous : { left, top }));
  }, [placement]);
  useLayoutEffect(() => {
    if (!open) return;
    place();
    // Content that changes size while open (one view of a menu to the next) is placed again.
    const grown = typeof ResizeObserver === "undefined" || !contentRef.current ? null : new ResizeObserver(place);
    if (contentRef.current) grown?.observe(contentRef.current);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      grown?.disconnect();
      setPosition(null);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, place]);
  useEffect(() => {
    if (!open) return;
    const root = rootRef.current;
    contentRef.current?.focus();
    return () => {
      root?.querySelector<HTMLElement>("[aria-controls]")?.focus();
    };
  }, [open]);

  const onClick = trigger.props.onClick as ((event: unknown) => void) | undefined;
  return (
    <span ref={rootRef} className={`relative inline-block ${rootClassName ?? ""}`}>
      {cloneElement(trigger, {
        "aria-expanded": open,
        "aria-controls": id,
        "aria-haspopup": "dialog",
        onClick: (event: unknown) => {
          onClick?.(event);
          setOpen((value) => !value);
        },
      })}
      {open &&
        createPortal(
          <div
            ref={contentRef}
            id={id}
            role="dialog"
            aria-label={label}
            tabIndex={-1}
            style={{ position: "fixed", left: position?.left ?? 0, top: position?.top ?? 0, opacity: position ? 1 : 0 }}
            className={`raised z-50 min-w-48 max-w-[calc(100vw-1rem)] rounded border border-line p-3 text-ink shadow-lg focus:outline-none ${className ?? ""}`}
          >
            {typeof children === "function" ? children(close) : children}
          </div>,
          document.body,
        )}
    </span>
  );
}
