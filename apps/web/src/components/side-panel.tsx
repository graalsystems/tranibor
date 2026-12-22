// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The console's one right side panel (S63-53; made an overlay by S91-36, product owner 2026-12-22: "a side panel
 * opening on the right must not shift the content, it lies over it; a click anywhere else closes it"). Every panel
 * that opens on the right edge is this component: the Ask and Artifacts previews, a run's step, a setup procedure,
 * and, through `Drawer` and `InstallDrawer`, every form drawer.
 *
 * - It lies OVER the page, fixed to the right edge under the 48 px top bar, with its own scroll: the page under it
 *   keeps its width and its layout. Below 640 px it takes the whole width. The non-modal panel is portaled to the
 *   body, so that no ancestor of the caller clips it or becomes its containing block.
 * - A press anywhere outside closes it (light dismiss), and so do Escape and its Close button. A press inside
 *   something the panel opened that is drawn elsewhere (a popover, a menu, a confirmation portaled to the body) is
 *   counted as inside: the React tree carries it through the panel. A press on an element marked with
 *   `SIDE_PANEL_KEEP` (the control that opens or switches the panel, the toasts) does not close it either.
 * - Non-modal (the default): `role="dialog"` without `aria-modal`, the page stays interactive and is not inert.
 *   The focus moves in on open and returns to the opener when it closes by Escape or its button; closed by a press
 *   elsewhere, the focus goes where the person pressed. A panel the page opens by itself (`takeFocus={false}`)
 *   leaves the focus where the person is typing.
 * - Modal (`modal`): a native `<dialog>` shown modal, for a form drawer: the page is inert behind a light
 *   backdrop, the focus stays inside, a press on the backdrop closes it.
 * - Unsaved input is not thrown away by a stray press (coordinator's review of S91-36): once a field inside the
 *   panel took an `input` or `change` event since it opened (or while `dirty` is true, which a form that knows its
 *   state passes and which overrides that detection), a press outside or on the backdrop does not close it. It says
 *   so in a polite live region of its header and leaves the focus where it is; Escape and Close still close it.
 * - The non-modal panel's width (420 px by default) is resized by a keyboard-accessible separator and kept in the
 *   browser. The slide-in is dropped under `prefers-reduced-motion` (`globals.css`).
 */

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useMessages } from "@/lib/i18n";
import { storedName } from "@/lib/stored-names";
import { buttonClasses } from "./ui";

export const SIDE_PANEL_WIDTH_KEY = storedName("side-panel.width");
export const SIDE_PANEL_DEFAULT_WIDTH = 420;
export const SIDE_PANEL_MIN_WIDTH = 320;
export const SIDE_PANEL_MAX_WIDTH = 800;
const STEP = 16;
const BIG_STEP = 64;

/**
 * The attribute that keeps an open side panel open when the press lands on its element: the control that opens or
 * switches the panel (it toggles or replaces the content by itself) and a region the panel speaks through (toasts).
 * Spread `keepsSidePanel` on such an element.
 */
export const SIDE_PANEL_KEEP = "data-side-panel-keep";
export const keepsSidePanel = { [SIDE_PANEL_KEEP]: "" } as const;

/** Where every panel sits: over the page, on the right edge, under the 48 px top bar, full width on a phone. */
const PLACEMENT =
  "tranibor-side-panel raised fixed top-12 right-0 bottom-0 z-30 w-full border-l border-line text-ink focus:outline-none sm:w-[var(--side-panel-width)] sm:max-w-[calc(100vw-1rem)]";

export function clampPanelWidth(width: number): number {
  if (!Number.isFinite(width)) return SIDE_PANEL_DEFAULT_WIDTH;
  return Math.min(SIDE_PANEL_MAX_WIDTH, Math.max(SIDE_PANEL_MIN_WIDTH, Math.round(width)));
}

function readWidth(fallback: number): number {
  if (typeof window === "undefined") return clampPanelWidth(fallback);
  try {
    const raw = window.localStorage.getItem(SIDE_PANEL_WIDTH_KEY);
    if (raw !== null && raw.trim() !== "" && Number.isFinite(Number(raw))) return clampPanelWidth(Number(raw));
  } catch {
    // A refused storage: the default width.
  }
  return clampPanelWidth(fallback);
}

function writeWidth(width: number): void {
  try {
    window.localStorage.setItem(SIDE_PANEL_WIDTH_KEY, String(width));
  } catch {
    // Not kept: the width holds for this page view.
  }
}

type SidePanelProps = {
  open: boolean;
  onClose: () => void;
  /** The heading, which names the dialog (`aria-labelledby`). */
  title: ReactNode;
  /** A short line above the heading: what kind of thing is shown. */
  eyebrow?: ReactNode;
  children: ReactNode;
  defaultWidth?: number;
  className?: string;
  /** False when nobody asked for it: opening must not interrupt what the person types. */
  takeFocus?: boolean;
  /** A form drawer: the page is inert behind a backdrop, the focus stays inside. */
  modal?: boolean;
  /** The Close button's accessible name, when the panel's subject says it better than "Close". */
  closeLabel?: string;
  testId?: string;
  closeTestId?: string;
  /**
   * Whether the panel holds unsaved input. Given, it decides; left out, any `input` or `change` event inside the
   * panel since it opened counts. A panel with nothing to lose (a preview whose controls only change the view)
   * passes `false`.
   */
  dirty?: boolean;
};

/**
 * The unsaved-input guard both forms share: an edit seen since the panel opened (or the caller's `dirty`), and
 * whether a press outside has just been refused. Both start over each time the panel opens.
 */
function useUnsaved(open: boolean, dirty: boolean | undefined) {
  const [edited, setEdited] = useState(false);
  const [warned, setWarned] = useState(false);
  const [wasOpen, setWasOpen] = useState(open);
  // Adjusted while rendering, as React advises for state that follows a prop: a new opening starts clean.
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setEdited(false);
      setWarned(false);
    }
  }
  const markEdited = useCallback(() => setEdited(true), []);
  return { dirty: dirty ?? edited, warned, warn: useCallback(() => setWarned(true), []), markEdited };
}

export function SidePanel(props: SidePanelProps) {
  return props.modal ? <ModalPanel {...props} /> : <OverlayPanel {...props} />;
}

function Header({
  id,
  title,
  eyebrow,
  onClose,
  closeLabel,
  closeTestId,
  warned,
}: {
  id: string;
  title: ReactNode;
  eyebrow?: ReactNode;
  onClose: () => void;
  closeLabel?: string;
  closeTestId?: string;
  /** A press outside was refused because the panel holds unsaved input. */
  warned: boolean;
}) {
  const { t } = useMessages();
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
      <div className="min-w-0">
        {eyebrow && <p className="text-xs text-ink-muted">{eyebrow}</p>}
        <h2 id={id} className="min-w-0 break-words text-base font-semibold text-ink">
          {title}
        </h2>
        {/* Always mounted: a screen reader announces only text added to a live region that already exists. A bare
            polite region rather than `role="status"`: the panel's content keeps its own status for itself. */}
        <p aria-live="polite" aria-atomic="true" data-testid="side-panel-unsaved" className="text-xs text-warn empty:hidden">
          {warned ? t("common.unsavedHint") : ""}
        </p>
      </div>
      <button type="button" onClick={onClose} aria-label={closeLabel} data-testid={closeTestId} className={buttonClasses("ghost", "sm")}>
        {t("common.close")}
      </button>
    </div>
  );
}

function OverlayPanel({
  open,
  onClose,
  title,
  eyebrow,
  children,
  defaultWidth = SIDE_PANEL_DEFAULT_WIDTH,
  className,
  takeFocus = true,
  closeLabel,
  testId,
  closeTestId,
  dirty,
}: SidePanelProps) {
  const { t } = useMessages();
  const ref = useRef<HTMLDivElement>(null);
  const unsaved = useUnsaved(open, dirty);
  const titleId = useId();
  const [width, setWidth] = useState(() => readWidth(defaultWidth));
  const widthRef = useRef(width);
  // The native press the panel's own React tree saw last: a portal it rendered is inside, wherever it is drawn.
  const pressedInside = useRef<Event | null>(null);
  // Closed by a press elsewhere: the focus goes where the person pressed, not back to the opener.
  const closedOutside = useRef(false);

  const update = useCallback((next: number, persist: boolean) => {
    const clamped = clampPanelWidth(next);
    widthRef.current = clamped;
    setWidth(clamped);
    if (persist) writeWidth(clamped);
  }, []);

  // Focus in on open, back to the opener on close (or on unmount while open).
  useEffect(() => {
    if (!open) return;
    closedOutside.current = false;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const panel = ref.current;
    const giveBack = () => {
      if (closedOutside.current || !opener?.isConnected) return;
      if (takeFocus || panel?.contains(document.activeElement)) opener.focus({ preventScroll: true });
    };
    if (takeFocus) {
      panel?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
      if (panel && !panel.contains(document.activeElement)) panel.focus();
    }
    return giveBack;
    // Only the opening moves the focus: `takeFocus` says how the panel was opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Escape closes, wherever the focus is; a popover inside has claimed it first when it prevented the default.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const { dirty: unsavedDirty, warn } = unsaved;
  // A press outside closes it. Listened to on the document in the bubble phase: by then the panel's own capture
  // handler has marked a press inside it, portals included.
  useEffect(() => {
    if (!open) return;
    const onPress = (event: Event) => {
      if (event === pressedInside.current) return;
      // Only the main button: a right click opens a context menu, not a dismissal.
      if ((event as globalThis.PointerEvent).button > 0) return;
      const target = event.target;
      if (!(target instanceof Node) || !target.isConnected) return;
      if (ref.current?.contains(target)) return;
      // The page's own scrollbar reports the root element.
      if (target === document.documentElement) return;
      if (target instanceof Element && target.closest(`[${SIDE_PANEL_KEEP}]`)) return;
      if (unsavedDirty) {
        // Unsaved input: the panel stays, says how to close it, and the press does not move the focus out.
        event.preventDefault();
        warn();
        return;
      }
      closedOutside.current = true;
      onClose();
    };
    document.addEventListener("pointerdown", onPress);
    return () => document.removeEventListener("pointerdown", onPress);
  }, [open, onClose, unsavedDirty, warn]);

  const onHandleKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? BIG_STEP : STEP;
    const current = widthRef.current;
    // The panel is on the right edge: Left widens it, Right narrows it.
    const next =
      event.key === "ArrowLeft"
        ? current + step
        : event.key === "ArrowRight"
          ? current - step
          : event.key === "Home"
            ? SIDE_PANEL_MIN_WIDTH
            : event.key === "End"
              ? SIDE_PANEL_MAX_WIDTH
              : null;
    if (next === null) return;
    event.preventDefault();
    update(next, true);
  };

  const onHandlePointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const move = (e: globalThis.PointerEvent) => update(window.innerWidth - e.clientX, false);
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      writeWidth(widthRef.current);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  if (!open || typeof document === "undefined") return null;
  // Portaled to the body: no transformed or clipping ancestor of the caller can move or cut a panel that is fixed to
  // the window, and the React tree still carries the presses inside it (the capture handler below).
  return createPortal(
    <div
      ref={ref}
      role="dialog"
      aria-labelledby={titleId}
      tabIndex={-1}
      data-side-panel=""
      data-testid={testId}
      onPointerDownCapture={(event) => {
        pressedInside.current = event.nativeEvent;
      }}
      onInputCapture={unsaved.markEdited}
      onChangeCapture={unsaved.markEdited}
      style={{ "--side-panel-width": `${width}px` } as CSSProperties}
      className={`${PLACEMENT} flex flex-col ${className ?? ""}`}
    >
      {/* The WAI-ARIA window splitter: a focusable separator the keyboard resizes. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the splitter takes the arrow keys */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label={t("common.resize")}
        aria-valuenow={width}
        aria-valuemin={SIDE_PANEL_MIN_WIDTH}
        aria-valuemax={SIDE_PANEL_MAX_WIDTH}
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a focusable separator is the window splitter
        tabIndex={0}
        onKeyDown={onHandleKey}
        onPointerDown={onHandlePointerDown}
        className="absolute inset-y-0 -left-1 hidden w-2 cursor-col-resize hover:bg-line focus-visible:bg-line sm:block"
      />
      <Header id={titleId} title={title} eyebrow={eyebrow} onClose={onClose} closeLabel={closeLabel} closeTestId={closeTestId} warned={unsaved.warned} />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">{children}</div>
    </div>,
    document.body,
  );
}

function ModalPanel({ open, onClose, title, eyebrow, children, defaultWidth = 672, className, closeLabel, testId, closeTestId, dirty }: SidePanelProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const unsaved = useUnsaved(open, dirty);
  // The opener, read before the dialog takes the focus, gets it back however the drawer goes (closed or unmounted).
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => {
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
  }, [open]);
  // Escape closes it where the browser does not (jsdom has no dialog behaviour; a browser also sends `cancel`), and
  // only the dialog the key is for: the one holding the focus, else the last one open. A confirmation opened inside it
  // closes alone, and a popover that claimed Escape keeps it open.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: globalThis.KeyboardEvent) => {
      const dialog = ref.current;
      if (event.key !== "Escape" || event.defaultPrevented || !dialog) return;
      const owner = event.target instanceof Element ? event.target.closest("dialog") : null;
      const last = [...document.querySelectorAll("dialog[open]")].at(-1);
      if ((owner ?? last) === dialog) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      // jsdom has no `showModal`: the attribute is enough to show it there.
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    }
    if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      data-side-panel=""
      data-testid={testId}
      onClose={onClose}
      onCancel={onClose}
      // The panel fills the dialog: a press whose target is the dialog itself landed on its backdrop.
      onPointerDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (unsaved.dirty) {
          // Unsaved input: a stray press on the backdrop does not discard it; the header says how to close.
          event.preventDefault();
          unsaved.warn();
          return;
        }
        onClose();
      }}
      onInputCapture={unsaved.markEdited}
      onChangeCapture={unsaved.markEdited}
      style={{ "--side-panel-width": `${defaultWidth}px` } as CSSProperties}
      // The user agent centres a modal dialog and caps its size: it is pinned to the right edge instead. No display
      // class: a closed dialog must keep the user agent's `display: none`, or it would cover the page's right edge.
      className={`${PLACEMENT} left-auto m-0 h-[calc(100dvh-3rem)] max-h-none max-w-full overflow-hidden p-0 backdrop:bg-ink/30 ${className ?? ""}`}
    >
      {open && (
        <div className="flex h-full min-h-0 flex-col">
          <Header id={titleId} title={title} eyebrow={eyebrow} onClose={onClose} closeLabel={closeLabel} closeTestId={closeTestId} warned={unsaved.warned} />
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">{children}</div>
        </div>
      )}
    </dialog>
  );
}
