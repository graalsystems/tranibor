// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState, type RefObject } from "react";

/** How many times a page may take the keyboard by itself before it is stopped. */
export const TAKEN_AT_MOST = 3;
/** Where no event says that the focus moved (a console that is not the active window), it is looked at this often. */
const LOOK_MS = 100;

/**
 * Keeps the keyboard where the person put it while a page a model wrote runs (S95-15, ADR 0296 point 9).
 *
 * A frame may call `focus()` on itself at any time, and no attribute stops it in the three engines: what the person
 * then types in the console goes to the page, which can send it out. So the person is in the page only once they went
 * there: by the cover that lies over it (a click, a tap, Enter), or with the Tab key from the element just before or
 * just after it. As soon as the focus is anywhere else in the console they are not, and a page that takes it gives it
 * back at once. The third time it is stopped (`onTaken`): a key typed in the instant between the two is lost to it.
 */
export function useKeptFocus({
  frame,
  cover,
  after,
  running,
  onTaken,
}: {
  frame: RefObject<HTMLIFrameElement | null>;
  /** What lies over the page until the person goes in it: the element just before it for the Tab key. */
  cover: RefObject<HTMLElement | null>;
  /** The element just after it. */
  after: RefObject<HTMLElement | null>;
  running: boolean;
  onTaken: () => void;
}): { inside: boolean; enter: () => void } {
  const [inside, setInside] = useState(false);
  // Read by the listeners in the same event, before any render.
  const there = useRef(false);
  const taken = useRef(onTaken);
  useEffect(() => {
    taken.current = onTaken;
  });
  const move = (now: boolean) => {
    there.current = now;
    setInside(now);
  };

  useEffect(() => {
    if (!running) return;
    const focused = () => (document.activeElement instanceof HTMLElement && document.activeElement !== frame.current ? document.activeElement : null);
    /** Where the person was last in the console; null once they pressed where nothing takes the focus. */
    let last = focused();
    let times = 0;
    const giveBack = () => {
      const page = frame.current;
      if (!page || there.current || document.activeElement !== page) return;
      if (last?.isConnected) last.focus({ preventScroll: true });
      // Nothing to go back to, or it no longer takes the focus: the page loses it all the same.
      if (document.activeElement === page) page.blur();
      times += 1;
      if (times >= TAKEN_AT_MOST) taken.current();
    };
    const look = () => {
      giveBack(); // an engine that runs the page in this process tells the window while the page is still asking
      setTimeout(giveBack, 0);
    };
    const back = (event: Event) => {
      if (event.target === frame.current) return giveBack();
      move(false);
      last = event.type === "focusin" ? focused() : null;
    };
    const tab = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const from = event.target as Node | null;
      if (event.shiftKey ? after.current?.contains(from) : cover.current?.contains(from)) move(true);
    };
    const every = setInterval(giveBack, LOOK_MS);
    window.addEventListener("blur", look);
    document.addEventListener("focusout", look, true);
    document.addEventListener("focusin", back, true);
    document.addEventListener("pointerdown", back, true);
    document.addEventListener("keydown", tab, true);
    return () => {
      move(false);
      clearInterval(every);
      window.removeEventListener("blur", look);
      document.removeEventListener("focusout", look, true);
      document.removeEventListener("focusin", back, true);
      document.removeEventListener("pointerdown", back, true);
      document.removeEventListener("keydown", tab, true);
    };
  }, [running, frame, cover, after]);

  return {
    inside,
    enter: () => {
      move(true);
      frame.current?.focus();
    },
  };
}
