// SPDX-License-Identifier: Apache-2.0
"use client";

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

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

/** True when the page itself scrolls; by identity, as `instanceof Window` is false under jsdom. */
function isPage(scroller: HTMLElement | Window): scroller is Window {
  return scroller === window;
}

/**
 * Where the scroller is and where its end is. On the page, the end is the bottom of `frame` when there is one (the
 * discussion, its box last), not the bottom of the document: the page's footer lies below it, and scrolling to
 * the document's end would lift the box off the bottom of the window (S63-91).
 */
function metrics(scroller: HTMLElement | Window, frame: HTMLElement | null) {
  if (isPage(scroller)) {
    const height = frame ? frame.getBoundingClientRect().bottom + window.scrollY : document.documentElement.scrollHeight;
    return { top: window.scrollY, height, view: window.innerHeight };
  }
  return { top: scroller.scrollTop, height: scroller.scrollHeight, view: scroller.clientHeight };
}

/** The scroll position that shows the end. */
function endOf(scroller: HTMLElement | Window, frame: HTMLElement | null): number {
  const m = metrics(scroller, frame);
  return isPage(scroller) && frame ? Math.max(0, m.height - m.view) : m.height;
}

/**
 * Keeps the end of a thread in view as text and steps arrive, but only while the person is near the end:
 * once they scroll up to read, nothing moves under them until they come back down or send something
 * (`follow()` pins again). `change` is whatever grows the thread. `away` is true while the person reads above
 * the end, for a "go to the latest" button; `toEnd()` scrolls there smoothly and follows again. `frame`, when the
 * page itself scrolls, is what "the end" is the bottom of (the discussion and its box, not the page's footer).
 */
export function useAutoScroll(
  anchor: RefObject<HTMLElement | null>,
  change: unknown,
  frame?: RefObject<HTMLElement | null>,
): { follow: () => void; away: boolean; toEnd: () => void } {
  const pinned = useRef(true);
  const [away, setAway] = useState(false);

  useEffect(() => {
    const scroller = scrollerOf(anchor.current);
    const onScroll = () => {
      const m = metrics(scroller, frame?.current ?? null);
      pinned.current = m.height - m.top - m.view <= NEAR_END_PX;
      setAway(!pinned.current);
    };
    scroller.addEventListener("scroll", onScroll, { passive: true });
    return () => scroller.removeEventListener("scroll", onScroll);
  }, [anchor, frame]);

  useEffect(() => {
    if (!pinned.current) return;
    const scroller = scrollerOf(anchor.current);
    const top = endOf(scroller, frame?.current ?? null);
    if (isPage(scroller)) window.scrollTo({ top });
    else scroller.scrollTop = top;
  }, [anchor, frame, change]);

  function toEnd() {
    pinned.current = true;
    setAway(false);
    const scroller = scrollerOf(anchor.current);
    const top = endOf(scroller, frame?.current ?? null);
    const smooth = typeof window.matchMedia === "function" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    scroller.scrollTo({ top, behavior: smooth ? "smooth" : "auto" });
  }

  return { follow: useCallback(() => void (pinned.current = true), []), away, toEnd };
}
