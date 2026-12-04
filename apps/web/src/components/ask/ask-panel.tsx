// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The state of the Ask panel and its keyboard (S63-56, ADR 0236). The provider sits at the layout level, so the
 * panel, the discussion it shows and the focus survive client navigation: a person who opens it on a ticket and
 * goes to the project finds it open, on the same discussion.
 *
 * Keyboard: Ctrl+K (Cmd+K) and Ctrl+/ open the panel from anywhere, "/" does when the person is not typing
 * (an input, a textarea, a select or a contenteditable). With the panel open they put the cursor in its box. On
 * the full Ask pages there is no panel: they put the cursor in the page's box.
 */

import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

/** What the panel remembers about the discussion it shows. */
export interface PanelDiscussion {
  id: string;
  /** Set when `reuse` brought back a discussion that already has messages: what to say about it. */
  reused: { lastActivity: string; messages: number } | null;
  /** The note shown above the thread after the person changed the focus (the focus' label). */
  note: string | null;
  /** True once the person chose the focus or the discussion: the route no longer decides it. */
  chosen: boolean;
}

export interface AskPanelApi {
  open: boolean;
  discussion: PanelDiscussion | null;
  /** Counts the requests to put the cursor in the panel's box (the shortcut with the panel already open). */
  focusTick: number;
  /** Opens the panel; `discussion` opens that discussion (from a list), else the one about the page. */
  openPanel: (options?: { discussion?: string }) => void;
  closePanel: () => void;
  setDiscussion: (discussion: PanelDiscussion | null) => void;
}

const NOOP: AskPanelApi = {
  open: false,
  discussion: null,
  focusTick: 0,
  openPanel: () => undefined,
  closePanel: () => undefined,
  setDiscussion: () => undefined,
};

const AskPanelContext = createContext<AskPanelApi>(NOOP);

/** The panel's state; outside a provider (a unit test of a page) it is inert. */
export function useAskPanel(): AskPanelApi {
  return useContext(AskPanelContext);
}

/** True when the keystroke lands where the person is writing: "/" must then be a character. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  return target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement;
}

/** True for the keystrokes that call Ask: Ctrl+K, Cmd+K, Ctrl+/ (alias), and a bare "/" outside a field. */
export function isAskShortcut(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey" | "isComposing" | "target">): boolean {
  if (event.isComposing) return false;
  const withCommand = event.ctrlKey || event.metaKey;
  if (withCommand && !event.altKey && (event.key.toLowerCase() === "k" || event.key === "/")) return true;
  return event.key === "/" && !withCommand && !event.altKey && !isTyping(event.target);
}

export function AskPanelProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [discussion, setDiscussion] = useState<PanelDiscussion | null>(null);
  const [focusTick, setFocusTick] = useState(0);

  const openPanel = useCallback((options?: { discussion?: string }) => {
    if (options?.discussion) {
      setDiscussion({ id: options.discussion, reused: null, note: null, chosen: true });
    }
    setOpen(true);
    setFocusTick((n) => n + 1);
  }, []);

  const closePanel = useCallback(() => setOpen(false), []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || !isAskShortcut(event)) return;
      event.preventDefault();
      if (pathname.startsWith("/ask")) {
        // The full page has its own box (the thread's, or the Ask home's, S63-90): that is where the cursor goes.
        document.querySelector<HTMLTextAreaElement>('[data-testid="composer"] textarea, [data-testid="start-composer"] textarea')?.focus();
        return;
      }
      openPanel();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openPanel, pathname]);

  const value = useMemo<AskPanelApi>(
    () => ({ open, discussion, focusTick, openPanel, closePanel, setDiscussion }),
    [open, discussion, focusTick, openPanel, closePanel],
  );
  return <AskPanelContext.Provider value={value}>{children}</AskPanelContext.Provider>;
}
