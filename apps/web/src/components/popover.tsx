// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A popover anchored to its trigger (S63-53): a click opens and closes it, Escape and a click outside close it,
 * the trigger carries `aria-expanded` and `aria-controls`, the focus moves into the content on open and returns
 * to the trigger on close. Not modal: nothing else on the page is made inert.
 */

import { cloneElement, useEffect, useId, useRef, useState, type ReactElement, type ReactNode } from "react";

export function Popover({
  trigger,
  children,
  label,
  className,
}: {
  /** The button that opens it; it receives `aria-expanded`, `aria-controls`, `aria-haspopup` and the click. */
  trigger: ReactElement<Record<string, unknown>>;
  children: ReactNode;
  /** The accessible name of the content. */
  label: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLSpanElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const root = rootRef.current;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // Capture phase and defaultPrevented: a panel around this popover does not close with it.
      event.preventDefault();
      setOpen(false);
    };
    const onPointer = (event: MouseEvent) => {
      if (root && event.target instanceof Node && !root.contains(event.target)) setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onPointer);
    contentRef.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onPointer);
      root?.querySelector<HTMLElement>("[aria-controls]")?.focus();
    };
  }, [open]);

  const onClick = trigger.props.onClick as ((event: unknown) => void) | undefined;
  return (
    <span ref={rootRef} className="relative inline-block">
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
          className={`raised absolute right-0 top-full z-40 mt-1 min-w-48 rounded border border-line p-3 text-ink shadow-lg focus:outline-none ${className ?? ""}`}
        >
          {children}
        </div>
      )}
    </span>
  );
}
