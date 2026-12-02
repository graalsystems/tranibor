// SPDX-License-Identifier: Apache-2.0
"use client";

import { useCallback, useEffect, useRef, type RefObject } from "react";

/** How far from the end the person may be and still be reading the end, in pixels. */
export const NEAR_END_PX = 80;

/** The nearest ancestor that scrolls, or the page itself. */
function scrollerOf(node: HTMLElement | null): HTMLElement | Window {
  for (let el = node?.parentElement ?? null; el; el = el.parentElement) {
    const overflow = getComputedStyle(el).overflowY;
    if (overflow === "auto" || overflow === "scroll") return el;
  }
  return window;
}

function metrics(scroller: HTMLElement | Window) {
  if (scroller instanceof Window) {
    const root = document.documentElement;
    return { top: window.scrollY, height: root.scrollHeight, view: window.innerHeight };
  }
  return { top: scroller.scrollTop, height: scroller.scrollHeight, view: scroller.clientHeight };
}

/**
 * Keeps the end of a thread in view as text and steps arrive, but only while the person is near the end:
 * once they scroll up to read, nothing moves under them until they come back down or send something
 * (`follow()` pins again). `change` is whatever grows the thread.
 */
export function useAutoScroll(anchor: RefObject<HTMLElement | null>, change: unknown): { follow: () => void } {
  const pinned = useRef(true);

  useEffect(() => {
    const scroller = scrollerOf(anchor.current);
    const onScroll = () => {
      const m = metrics(scroller);
      pinned.current = m.height - m.top - m.view <= NEAR_END_PX;
    };
    scroller.addEventListener("scroll", onScroll, { passive: true });
    return () => scroller.removeEventListener("scroll", onScroll);
  }, [anchor]);

  useEffect(() => {
    if (!pinned.current) return;
    const scroller = scrollerOf(anchor.current);
    if (scroller instanceof Window) window.scrollTo({ top: document.documentElement.scrollHeight });
    else scroller.scrollTop = scroller.scrollHeight;
  }, [anchor, change]);

  return { follow: useCallback(() => void (pinned.current = true), []) };
}
