// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A small modal question before a gesture that cannot be undone (S63-90): a native `<dialog>` shown modal (the
 * focus stays inside, Escape cancels, the page behind is inert), the focus on Cancel first, the verb on the
 * confirming button. An error of the gesture stays in the dialog, which stays open.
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
  onClose: () => void;
  onDone?: () => void;
}) {
  const { t } = useMessages();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      setError(cause instanceof Error ? cause.message : t("partsA.common.refused"));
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
            <p role="alert" className="text-sm text-failed-ink">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <span data-cancel className="contents">
              <Button onClick={dismiss} disabled={busy}>
                {cancel}
              </Button>
            </span>
            <Button tone="danger" onClick={() => void run()} disabled={busy}>
              {busy ? `${confirm}…` : confirm}
            </Button>
          </div>
        </div>
      )}
    </dialog>
  );
}
