// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A small modal question before a gesture that cannot be undone (S63-90): a native `<dialog>` shown modal (the
 * focus stays inside, Escape cancels, the page behind is inert), the focus on Cancel first, the verb on the
 * confirming button. An error of the gesture stays in the dialog, which stays open: a plain sentence from the
 * catalogues (`failed`), the server's own words (English, sometimes a correlation id) only behind "Details".
 */

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

export function ConfirmDialog({
  open,
  title,
  children,
  confirm,
  cancel,
  action,
  failed,
  blocked,
  onClose,
  onDone,
}: {
  open: boolean;
  title: string;
  children?: ReactNode;
  /** The verb of the confirming button: "Delete", not "OK". */
  confirm: string;
  cancel: string;
  action: () => Promise<unknown>;
  /** What the person reads when the gesture is refused, in their language; the catalogue's generic one if absent. */
  failed?: string;
  /** The confirming button waits: a field the dialog asks for is still empty. */
  blocked?: boolean;
  onClose: () => void;
  onDone?: () => void;
}) {
  const { t } = useMessages();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [busy, setBusy] = useState(false);
  // The gesture was refused: `detail` is the technical cause, shown only on demand (null: none to show).
  const [error, setError] = useState<{ detail: string | null } | null>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      // jsdom has no `showModal`: the attribute is enough to show it there.
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      // Cancel first: the safe answer is the one under the cursor.
      dialog.querySelector<HTMLButtonElement>("[data-cancel] button, button[data-cancel]")?.focus();
    }
    if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);

  function dismiss() {
    setError(null);
    onClose();
  }

  async function run() {
    setBusy(true);
    setError(null);
    try {
      await action();
      dismiss();
      onDone?.();
    } catch (cause) {
      setError({ detail: cause instanceof Error && cause.message ? cause.message : null });
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      data-testid="confirmation"
      onClose={dismiss}
      onCancel={(event) => {
        if (busy) event.preventDefault();
        else dismiss();
      }}
      className="raised m-auto w-[min(26rem,calc(100vw-2rem))] rounded-md border border-line p-0 text-ink shadow-lg backdrop:bg-black/40"
    >
      {open && (
        <div className="space-y-3 p-5">
          <h2 id={titleId} className="text-[15px] font-semibold text-ink">
            {title}
          </h2>
          {children && <div className="text-sm text-ink-muted">{children}</div>}
          {error && (
            <div role="alert" className="space-y-1 text-sm text-failed-ink">
              <p>{failed ?? t("confirm.failed")}</p>
              {error.detail && (
                <details className="text-xs text-ink-muted">
                  <summary className="cursor-pointer select-none">{t("confirm.details")}</summary>
                  <p data-verbatim data-testid="confirmation-detail" className="mt-1 break-words">
                    {error.detail}
                  </p>
                </details>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <span data-cancel className="contents">
              <Button onClick={dismiss} disabled={busy}>
                {cancel}
              </Button>
            </span>
            <Button tone="danger" onClick={() => void run()} disabled={busy || blocked}>
              {busy ? `${confirm}…` : confirm}
            </Button>
          </div>
        </div>
      )}
    </dialog>
  );
}
