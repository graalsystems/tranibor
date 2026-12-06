// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, type RefObject } from "react";

/**
 * Closes a floating element (a popover, a menu) while it is open (OR-1204-04): Escape and a press outside
 * `root` call `close`. Escape is listened to in the capture phase and marked handled, so a panel around the
 * element does not close with it. `also` is a second region counted as inside (a portaled panel). Without this, a menu stays open until its own trigger is clicked again.
 */
export function useDismiss(open: boolean, root: RefObject<HTMLElement | null>, close: () => void, also?: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      close();
    };
    const onPointer = (event: MouseEvent) => {
      const element = root.current;
      if (element && event.target instanceof Node && !element.contains(event.target) && !also?.current?.contains(event.target)) close();
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open, root, close, also]);
}
