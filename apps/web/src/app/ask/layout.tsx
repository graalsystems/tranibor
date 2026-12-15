// SPDX-License-Identifier: Apache-2.0
"use client";

import { PanelLeft, SquarePen, X } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { DiscussionSidebar, focusStartBox, isNewDiscussionShortcut } from "@/components/ask/discussion-sidebar";
import { useMessages } from "@/lib/i18n";

/**
 * Ask: the person's discussions on the left, the open one (or the start screen) on the right (S63-55, S63-90).
 * From 1024 px the list is a column that scrolls on its own; below, it is a drawer opened by "Discussions" and
 * closed by a choice, Escape or the backdrop. Ctrl+Shift+O (Cmd+Shift+O) opens a new discussion from anywhere in
 * Ask. On a small screen an open discussion takes the whole width; its head also links back to the list (S63-91).
 * At every width the open discussion fills the height under the top bar, so its box rests at the bottom of the
 * window even when the discussion is short (S63-91). While an artifact is previewed on the right (ADR 0295), the list
 * gives its room to the discussion, except on a very wide screen.
 */
export default function AskLayout({ children }: { children: ReactNode }) {
  const { t } = useMessages();
  const router = useRouter();
  const pathname = usePathname();
  const params = useParams<{ id?: string }>();
  const selected = params?.id ? decodeURIComponent(params.id) : undefined;
  const [drawer, setDrawer] = useState(false);
  const drawerId = useId();

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || !isNewDiscussionShortcut(event)) return;
      event.preventDefault();
      setDrawer(false);
      if (pathname === "/ask") focusStartBox();
      else router.push("/ask");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname, router]);

  return (
    // From 1024 px Ask is a window under the top bar: the list and the discussion scroll each on their own (the
    // thread keeps its end in view through its own scroller), and the list's top never leaves the screen.
    // Below, a column at least as tall: the discussion takes what the drawer's bar leaves.
    <div
      data-full-width
      className="group/ask -mt-8 -mb-8 flex min-h-[calc(100dvh-3rem)] flex-col lg:grid lg:h-[calc(100dvh-3rem)] lg:grid-cols-[17.5rem_minmax(0,1fr)] lg:gap-6 lg:max-[1799px]:has-[[data-artifact-preview]]:grid-cols-[minmax(0,1fr)]"
    >
      <aside className="hidden min-h-0 py-4 lg:flex lg:flex-col lg:max-[1799px]:group-has-[[data-artifact-preview]]/ask:hidden">
        <DiscussionSidebar selected={selected} />
      </aside>
      <div className="flex items-center gap-1 border-b border-line py-2 lg:hidden">
        <button
          type="button"
          aria-expanded={drawer}
          aria-controls={drawerId}
          onClick={() => setDrawer(true)}
          className="inline-flex h-9 items-center gap-2 rounded-md px-2 text-[13px] text-ink hover:bg-surface-muted pointer-coarse:min-h-11"
        >
          <PanelLeft size={16} aria-hidden />
          {t("ask.discussions")}
        </button>
        <Link
          href="/ask"
          aria-label={t("ask.newDiscussion")}
          title={t("ask.newDiscussion")}
          className="ml-auto inline-flex size-9 items-center justify-center rounded-md text-ink hover:bg-surface-muted pointer-coarse:size-11"
        >
          <SquarePen size={16} aria-hidden />
        </Link>
      </div>
      <SidebarDrawer id={drawerId} open={drawer} onClose={() => setDrawer(false)} label={t("ask.discussions")} closeLabel={t("common.close")}>
        <DiscussionSidebar selected={selected} onNavigate={() => setDrawer(false)} />
      </SidebarDrawer>
      {/* An open discussion has no bottom padding here: its box carries its own, at the bottom edge. */}
      <div className="flex min-w-0 flex-1 flex-col py-6 has-[[data-ask-discussion]]:pb-0 lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain lg:px-1">
        {children}
      </div>
    </div>
  );
}

/** The list on a small screen: a modal drawer from the left (a native `<dialog>`: focus kept inside, Escape closes). */
function SidebarDrawer({
  id,
  open,
  onClose,
  label,
  closeLabel,
  children,
}: {
  id: string;
  open: boolean;
  onClose: () => void;
  label: string;
  closeLabel: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    }
    if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);
  return (
    // A click on the backdrop is a click on the dialog itself: it closes, as Escape does (the keyboard path).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions, jsx-a11y/click-events-have-key-events
    <dialog
      ref={ref}
      id={id}
      aria-label={label}
      // `close` and `cancel` do not bubble in the page, but React hands a nested dialog's (the delete confirmation's)
      // to this one's handlers too: only the drawer's own close it.
      onClose={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onCancel={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      className="raised fixed inset-y-0 left-0 m-0 h-dvh max-h-dvh w-[min(20rem,calc(100vw-3rem))] border-r border-line p-0 text-ink backdrop:bg-black/40 lg:hidden"
    >
      {open && (
        <div className="flex h-full flex-col gap-2 p-3">
          <div className="flex justify-end">
            <button
              type="button"
              onClick={onClose}
              aria-label={closeLabel}
              className="inline-flex size-8 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:size-11"
            >
              <X size={16} aria-hidden />
            </button>
          </div>
          <div className="min-h-0 flex-1">{children}</div>
        </div>
      )}
    </dialog>
  );
}
