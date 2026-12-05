// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A popover anchored to its trigger (S63-53): a click opens and closes it, Escape and a click outside close it,
 * the trigger carries `aria-expanded` and `aria-controls`, the focus moves into the content on open and returns
 * to the trigger on close. Not modal: nothing else on the page is made inert. Content that navigates (a list of
 * links) takes `children` as a function of `close`, and calls it when an entry is chosen: the popover lives in
 * the layout, which a client navigation keeps, so it would otherwise stay open over the page it led to. Open, it
 * stays on the screen: never wider than the screen, and shifted sideways when its trigger is far along (S63-91b);
 * and it opens on the other side of its trigger when its own side has no room for it and the other has more
 * (S63-92: the model menu of the home's box, in the middle of the page, ran up under the top bar).
 */

import { useDismiss } from "@/lib/use-dismiss";
import { cloneElement, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactElement, type ReactNode } from "react";

/** The room kept between an open popover and the screen's edges, in px. */
const EDGE = 8;

/**
 * How far to shift a popover sideways so that it stays on the screen: it opens at its trigger's start or end, and a
 * trigger far along a narrow screen (the effort chip after the Research switch, at 390 px) would push a 288 px
 * menu past the right edge, cut its words and let the page scroll sideways (S63-91b). Negative is to the left.
 */
export function shiftIntoView(left: number, right: number, width: number): number {
  let dx = 0;
  if (right > width - EDGE) dx = width - EDGE - right;
  if (left + dx < EDGE) dx = EDGE - left;
  return dx;
}

/** The gap between an open popover and its trigger, in px (`mt-1`, `mb-1`). */
const GAP = 4;

/**
 * Which side of its trigger a popover opens on: the one asked for when the popover fits there, else the side with
 * more room (S63-92). `above` and `below` are the room between the trigger and the visible area's edges.
 */
export function sideWithRoom(
  asked: "above" | "below",
  height: number,
  room: { above: number; below: number },
): "above" | "below" {
  const other = asked === "above" ? "below" : "above";
  return room[asked] >= height + GAP || room[asked] >= room[other] ? asked : other;
}

/**
 * The part of the window a popover inside `element` can be seen in, vertically: under the console's sticky top
 * bar, and inside every ancestor that clips what overflows it (the thread's own scroller from 1024 px).
 */
function visibleBand(element: HTMLElement): { top: number; bottom: number } {
  let top = EDGE;
  let bottom = window.innerHeight - EDGE;
  const bar = document.querySelector("[data-top-bar]")?.getBoundingClientRect();
  if (bar && bar.height > 0) top = Math.max(top, bar.bottom + EDGE);
  for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) {
    if (getComputedStyle(node).overflowY === "visible") continue;
    const box = node.getBoundingClientRect();
    top = Math.max(top, box.top);
    bottom = Math.min(bottom, box.bottom);
  }
  return { top, bottom };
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
  useDismiss(open, rootRef, close);
  useLayoutEffect(() => {
    const content = contentRef.current;
    if (!open || !content) return;
    const fit = () => {
      content.style.transform = "";
      Object.assign(content.style, { top: "", bottom: "", marginTop: "", marginBottom: "" });
      const root = rootRef.current;
      const { height } = content.getBoundingClientRect();
      // jsdom has no layout: a popover with no height stays where it was asked to open.
      if (root && height > 0) {
        const trigger = root.getBoundingClientRect();
        const band = visibleBand(root);
        const side = sideWithRoom(placement, height, { above: trigger.top - band.top, below: band.bottom - trigger.bottom });
        if (side !== placement) {
          Object.assign(
            content.style,
            side === "below"
              ? { top: "100%", bottom: "auto", marginTop: `${GAP}px`, marginBottom: "0" }
              : { top: "auto", bottom: "100%", marginTop: "0", marginBottom: `${GAP}px` },
          );
        }
        content.dataset.side = side;
      }
      const { left, right } = content.getBoundingClientRect();
      // The layout viewport without its scrollbar; jsdom has no layout and says 0.
      const width = document.documentElement.clientWidth || window.innerWidth;
      const dx = shiftIntoView(left, right, width);
      content.style.transform = dx ? `translateX(${dx}px)` : "";
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [open, placement]);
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
      {open && (
        <div
          ref={contentRef}
          id={id}
          role="dialog"
          aria-label={label}
          tabIndex={-1}
          className={`raised absolute z-40 ${placement === "above" ? "bottom-full left-0 mb-1" : "right-0 top-full mt-1"} min-w-48 max-w-[calc(100vw-1rem)] rounded border border-line p-3 text-ink shadow-lg focus:outline-none ${className ?? ""}`}
        >
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </span>
  );
}
