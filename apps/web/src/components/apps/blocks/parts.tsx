// SPDX-License-Identifier: Apache-2.0
"use client";

/** What the blocks share (S112-31): a thumb's buttons, a stranger's text, a sheet. */
import { useEffect, useId, useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";

/** A text of a customer or of an outside message: its own direction, broken anywhere. */
export const ANYWHERE = "min-w-0 [overflow-wrap:anywhere]";

const BUTTON =
  "inline-flex min-h-11 min-w-0 items-center justify-center rounded border px-4 py-2 text-center text-base font-medium " +
  "[overflow-wrap:anywhere] focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-60";

/**
 * The accent is only ever a fill, with the text the shell chose for it: an installation may take the
 * darkest or the lightest colour. The border keeps a pale button visible.
 */
export const BUTTONS = {
  primary: cn(BUTTON, "border-line-strong bg-primary text-primary-foreground"),
  quiet: cn(BUTTON, "border-line-strong bg-raised text-ink"),
  danger: cn(BUTTON, "border-danger-line bg-raised text-danger-text"),
};

export const LINK = "inline-flex min-h-11 items-center text-ink underline [overflow-wrap:anywhere]";

/**
 * The second tap of a double tap lands on what the first one just drew: before this long, it is not a
 * press on what the person has read.
 */
export const READ_FIRST_MS = 400;

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A sheet from the bottom of the phone, a dialog on a wider screen. Focus stays inside, Escape closes it,
 * and focus goes back where it was, never into a partner's page: a frame has the keyboard by a press of the
 * person, and `useKeptFocus` counts any other way in as taken. `onClose` absent: it cannot be closed now.
 */
export function Sheet({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose?: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      const box = panel.current;
      if (!box) return;
      if (event.key === "Escape") {
        event.preventDefault();
        close.current?.();
        return;
      }
      if (event.key !== "Tab") return;
      const inside = [...box.querySelectorAll<HTMLElement>(FOCUSABLE)];
      const first = inside[0];
      const last = inside[inside.length - 1];
      const at = document.activeElement;
      const out = !box.contains(at) || at === box;
      if (event.shiftKey ? out || at === first : out || at === last) {
        event.preventDefault();
        ((event.shiftKey ? last : first) ?? box).focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      if (before?.isConnected && !(before instanceof HTMLIFrameElement)) before.focus();
    };
  }, []);

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 md:items-center">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        tabIndex={-1}
        className="raised flex max-h-[90dvh] w-full max-w-lg flex-col gap-4 overflow-y-auto rounded-t-md border border-line p-4 pb-[max(1rem,env(safe-area-inset-bottom))] text-ink md:rounded-md"
      >
        <h2 id={id} className={cn("text-lg font-semibold", ANYWHERE)}>
          <bdi>{title}</bdi>
        </h2>
        {children}
      </div>
    </div>
  );
}
