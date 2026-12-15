// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A non-modal side panel (S63-53, the Ask redesign): an `<aside role="complementary">` on the right edge.
 * Unlike `Drawer` (a modal `<dialog>`), it has no backdrop, does not trap the focus and leaves the page
 * behind interactive: the person keeps working while the conversation stays open.
 *
 * - Focus moves into the panel on open and returns to the opener on close; Escape closes it. A panel the page
 *   opens by itself (`takeFocus={false}`) leaves the focus where the person is typing.
 * - Its width (420 px by default) is resized by a keyboard-accessible separator and kept in the browser.
 * - Beside the page (from 1024 px) it sits under the 48 px top bar; below, it covers the page.
 * - While open it publishes `--tranibor-side-panel-width` on <html>, so the layout can pad the main content.
 * - The slide-in is dropped under `prefers-reduced-motion` (`globals.css`).
 */

import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { useMessages } from "@/lib/i18n";
import { storedName } from "@/lib/stored-names";
import { buttonClasses } from "./ui";

export const SIDE_PANEL_WIDTH_VAR = "--tranibor-side-panel-width";
export const SIDE_PANEL_WIDTH_KEY = storedName("side-panel.width");
export const SIDE_PANEL_DEFAULT_WIDTH = 420;
export const SIDE_PANEL_MIN_WIDTH = 320;
export const SIDE_PANEL_MAX_WIDTH = 800;
const STEP = 16;
const BIG_STEP = 64;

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

export function SidePanel({
  open,
  onClose,
  label,
  children,
  defaultWidth = SIDE_PANEL_DEFAULT_WIDTH,
  className,
  takeFocus = true,
}: {
  open: boolean;
  onClose: () => void;
  /** The accessible name of the landmark. */
  label: string;
  children: ReactNode;
  defaultWidth?: number;
  className?: string;
  /** False when nobody asked for it: opening must not interrupt what the person types. */
  takeFocus?: boolean;
}) {
  const { t } = useMessages();
  const ref = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(() => readWidth(defaultWidth));
  const widthRef = useRef(width);

  const update = useCallback((next: number, persist: boolean) => {
    const clamped = clampPanelWidth(next);
    widthRef.current = clamped;
    setWidth(clamped);
    if (persist) writeWidth(clamped);
  }, []);

  // Focus in on open, back to the opener on close (or on unmount while open).
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const panel = ref.current;
    if (!takeFocus) return () => void (panel?.contains(document.activeElement) && opener?.isConnected && opener.focus());
    panel?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    if (panel && !panel.contains(document.activeElement)) panel.focus();
    return () => {
      if (opener?.isConnected) opener.focus();
    };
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

  // The layout pads the main content by this variable while the panel is open.
  useEffect(() => {
    if (!open) return;
    const root = document.documentElement;
    root.style.setProperty(SIDE_PANEL_WIDTH_VAR, `${width}px`);
    return () => {
      root.style.removeProperty(SIDE_PANEL_WIDTH_VAR);
    };
  }, [open, width]);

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

  if (!open) return null;
  return (
    <aside
      ref={ref}
      // `aside` is the complementary landmark by itself (an explicit role is redundant); the label names it.
      aria-label={label}
      tabIndex={-1}
      style={{ width: `${width}px`, maxWidth: "100vw" }}
      className={`tranibor-side-panel raised fixed inset-y-0 right-0 z-30 lg:top-12 flex flex-col border-l border-line text-ink focus:outline-none ${className ?? ""}`}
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
        className="absolute inset-y-0 -left-1 w-2 cursor-col-resize hover:bg-line focus-visible:bg-line"
      />
      <div className="flex items-center justify-between gap-4 border-b border-line px-4 py-3">
        <h2 className="min-w-0 truncate text-base font-semibold text-ink">
          {label}
        </h2>
        <button type="button" onClick={onClose} className={buttonClasses("ghost", "sm")}>
          {t("common.close")}
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
    </aside>
  );
}
