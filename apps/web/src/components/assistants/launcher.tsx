// SPDX-License-Identifier: Apache-2.0
"use client";

import { MessageCircle } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { DiscussPanel } from "@/components/assistants/discuss-panel";
import { Drawer, buttonClasses } from "@/components/ui";
import type { DiscussionScope } from "@/lib/assistants-api";

/** What the page the person is on is about: a ticket, a project, else everything (ADR 0230 §1). */
export function scopeOfPath(pathname: string): { scope: DiscussionScope; subject?: string } {
  const match = /^\/p\/([^/]+)(?:\/items\/([^/]+))?(?:\/|$)/.exec(pathname);
  if (!match) return { scope: { kind: "organisation" } };
  const project = decodeURIComponent(match[1] ?? "");
  if (match[2]) return { scope: { kind: "work_item", ref: decodeURIComponent(match[2]) }, subject: `ticket of ${project}` };
  return { scope: { kind: "project", ref: project }, subject: project };
}

/**
 * The quick entry (ADR 0230 §9): a button, and Ctrl+/ from anywhere, that opens the same "ask" surface as
 * the pages, for the subject of the page the person is on. Asking leads to the full discussion page.
 */
export function Launcher() {
  const pathname = usePathname();
  // Open for one page: leaving it for a discussion closes the drawer without an effect.
  const [openFor, setOpenFor] = useState<string | null>(null);
  const open = openFor === pathname;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "/") {
        event.preventDefault();
        setOpenFor((value) => (value === pathname ? null : pathname));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname]);
  if (pathname.startsWith("/conversations") || pathname.startsWith("/login")) return null;
  const { scope, subject } = scopeOfPath(pathname);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpenFor(pathname)}
        aria-label="Ask the assistant"
        title="Ask the assistant (Ctrl+/)"
        className={`${buttonClasses("primary", "md")} fixed right-4 bottom-4 z-40 gap-2 shadow-lg`}
      >
        <MessageCircle aria-hidden className="size-4" />
        Ask
      </button>
      <Drawer open={open} onClose={() => setOpenFor(null)} title="Ask the assistant">
        <DiscussPanel scope={scope} subject={subject} />
        <Link href="/conversations" className="text-sm">
          Open full page
        </Link>
      </Drawer>
    </>
  );
}
