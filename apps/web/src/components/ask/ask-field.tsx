// SPDX-License-Identifier: Apache-2.0
"use client";

import { Search } from "lucide-react";
import { useMessages } from "@/lib/i18n";
import { useGlobalSearch } from "@/components/search/global-search";

/**
 * The search field of the top bar (S63-56, OR-1204-23): it looks like a search field and says its shortcut;
 * pressing it, or Ctrl+K or "/", opens the console's search (`GlobalSearchProvider`), a dialog over the page
 * that also asks the assistant. It is a button, not an input: the words are typed in the dialog, never in the
 * bar, so a question cannot end up in a URL.
 */
export function AskField({ compact = false, className = "" }: { compact?: boolean; className?: string }) {
  const { t } = useMessages();
  const { openSearch } = useGlobalSearch();
  if (compact) {
    return (
      <button
        type="button"
        onClick={openSearch}
        aria-label={t("ask.fieldLabel")}
        aria-keyshortcuts="Control+K /"
        aria-haspopup="dialog"
        className={`inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded px-2 text-[13px] text-ink hover:bg-surface-muted sm:px-3 ${className}`}
      >
        <Search aria-hidden className="size-4" strokeWidth={1.75} />
        {/* A phone's bar has no room for the word: the icon is the button there (its name is the label above). */}
        <span className="hidden sm:inline">{t("ask.fieldLabel")}</span>
      </button>
    );
  }
  return (
    <button
      type="button"
      onClick={openSearch}
      aria-keyshortcuts="Control+K /"
        aria-haspopup="dialog"
      data-testid="ask-field"
      className={`flex h-7 w-full max-w-sm items-center gap-2 rounded border border-line-strong bg-surface px-2.5 text-left text-[13px] text-ink-muted transition-colors hover:border-ink-subtle focus-visible:border-primary focus-visible:outline-none ${className}`}
    >
      <Search aria-hidden className="size-3.5 shrink-0" strokeWidth={1.75} />
      <span className="min-w-0 flex-1 truncate">{t("ask.fieldPlaceholder")}</span>
      <kbd className="shrink-0 rounded border border-line px-1.5 text-[11px] leading-5 text-ink-muted">{t("ask.fieldShortcut")}</kbd>
    </button>
  );
}
