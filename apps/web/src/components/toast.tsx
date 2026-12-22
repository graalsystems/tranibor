// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * Toasts (S63-53): short messages in a polite live region (`role="status"`), dismissed after a delay that
 * pauses while the pointer or the focus is on the toast, with an optional action button.
 * `<ToastProvider>` once near the root, `useToast()` anywhere under it.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMessages } from "@/lib/i18n";
import { keepsSidePanel } from "./side-panel";
import { buttonClasses } from "./ui";

export const TOAST_DURATION_MS = 6000;

export interface ToastInput {
  message: string;
  action?: { label: string; onAction: () => void };
  /** Milliseconds before it goes away; default 6000. */
  durationMs?: number;
}

interface ToastItem extends ToastInput {
  id: number;
}

type Push = (toast: ToastInput) => number;
const ToastContext = createContext<{ push: Push; dismiss: (id: number) => void } | null>(null);

export function useToast(): { toast: Push; dismiss: (id: number) => void } {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast must be used inside a ToastProvider");
  return { toast: context.push, dismiss: context.dismiss };
}

function ToastView({ item, onDismiss }: { item: ToastItem; onDismiss: (id: number) => void }) {
  const { t } = useMessages();
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (paused) return;
    const timer = setTimeout(() => onDismiss(item.id), item.durationMs ?? TOAST_DURATION_MS);
    return () => clearTimeout(timer);
  }, [paused, item.id, item.durationMs, onDismiss]);
  return (
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- hover and focus only pause the timer
    <div
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className="raised pointer-events-auto flex items-center gap-3 rounded border border-line px-3 py-2 text-sm text-ink shadow-lg"
    >
      <span>{item.message}</span>
      {item.action && (
        <button
          type="button"
          className={buttonClasses("secondary", "sm")}
          onClick={() => {
            item.action?.onAction();
            onDismiss(item.id);
          }}
        >
          {item.action.label}
        </button>
      )}
      <button type="button" className={buttonClasses("ghost", "sm")} onClick={() => onDismiss(item.id)}>
        {t("common.dismiss")}
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);
  const dismiss = useCallback((id: number) => setItems((all) => all.filter((item) => item.id !== id)), []);
  const push = useCallback<Push>((toast) => {
    const id = next.current++;
    setItems((all) => [...all, { ...toast, id }]);
    return id;
  }, []);
  const value = useMemo(() => ({ push, dismiss }), [push, dismiss]);
  const { t } = useMessages();
  return (
    <ToastContext.Provider value={value}>
      {children}
      {/* The region is always mounted: a screen reader only announces text added to a live region that already exists. */}
      {/* A press on a toast (its dismiss) leaves an open side panel open: the panel is what spoke through it. */}
      <div
        role="status"
        aria-live="polite"
        aria-label={t("common.notifications")}
        {...keepsSidePanel}
        className="pointer-events-none fixed bottom-4 left-4 z-50 flex flex-col gap-2"
      >
        {items.map((item) => (
          <ToastView key={item.id} item={item} onDismiss={dismiss} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}
