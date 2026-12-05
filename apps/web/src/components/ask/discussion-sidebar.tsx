// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { MoreHorizontal, Pencil, Pin, PinOff, Search, SquarePen, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Menu } from "@/components/menu";
import { Input } from "@/components/ui";
import { assistantsApi, type DiscussionFilter } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { intlLocale, relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { ConversationSummary } from "@tranibor/contracts/api";

/** The filters of the list, in the order people reach for them. */
export const FILTERS = ["all", "project", "work_item", "needs_ok", "pinned"] as const;
export type DiscussionView = (typeof FILTERS)[number];

/** What a view asks of the API: the server narrows, the page only shows. */
export function filterOf(view: DiscussionView, q: string): DiscussionFilter {
  const filter: DiscussionFilter = { q };
  if (view === "project" || view === "work_item") filter.scope_kind = view;
  if (view === "needs_ok") filter.needs_ok = true;
  if (view === "pinned") filter.pinned = true;
  return filter;
}

export type Bucket = "pinned" | "today" | "week" | "older";

/** Pinned first, then by how recent the last exchange is (the labels of the old Discussions page, S63-35). */
export function bucketOf(row: Pick<ConversationSummary, "pinned" | "last_activity_at">, now: number = Date.now()): Bucket {
  if (row.pinned) return "pinned";
  const age = now - new Date(row.last_activity_at).getTime();
  const day = 24 * 3600 * 1000;
  if (age < day) return "today";
  if (age < 7 * day) return "week";
  return "older";
}

const BUCKETS: Bucket[] = ["pinned", "today", "week", "older"];

/** The retention is said only when it is near (S63-90): a week or less. */
export const EXPIRY_SHOWN_DAYS = 7;

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** How long ago, in the fewest characters: "5 min", "3 h", "2 d", then a short date. */
export function shortAge(t: Translate, timestamp: string, now: number = Date.now()): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(timestamp)) / 60_000));
  if (minutes < 1) return t("ask.ageNow");
  if (minutes < 60) return t("ask.ageMinutes", { n: minutes });
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return t("ask.ageHours", { n: hours });
  const days = Math.floor(hours / 24);
  if (days < 7) return t("ask.ageDays", { n: days });
  return new Intl.DateTimeFormat(intlLocale(), { day: "numeric", month: "short" }).format(new Date(timestamp));
}

/** Ctrl+Shift+O, Cmd+Shift+O on a Mac: a new discussion (the shortcut of claude.ai and ChatGPT). */
export function isNewDiscussionShortcut(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey" | "isComposing">): boolean {
  return !event.isComposing && (event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && event.key.toLowerCase() === "o";
}

const noSubscription = () => () => undefined;

/** True on a Mac, where the shortcut is said with ⌘; false while the page renders on the server. */
function useIsMac(): boolean {
  return useSyncExternalStore(
    noSubscription,
    () => /Mac|iPhone|iPad/.test(navigator.platform),
    () => false,
  );
}

/** Puts the cursor in the Ask home's box, when the home is the page shown. */
export function focusStartBox(): void {
  document.querySelector<HTMLTextAreaElement>('[data-testid="start-composer"] textarea')?.focus();
}

/** "New discussion", at the top of the list: the empty Ask home, its shortcut in the tooltip and on the right. */
export function NewDiscussionLink({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useMessages();
  const mac = useIsMac();
  const keys = mac ? "⇧⌘O" : t("ask.newShortcut");
  return (
    <Link
      href="/ask"
      title={`${t("ask.newDiscussion")} (${keys})`}
      aria-keyshortcuts="Control+Shift+O Meta+Shift+O"
      onClick={() => {
        onNavigate?.();
        // Already on the home: the link goes nowhere, the cursor goes to the box.
        setTimeout(focusStartBox, 0);
      }}
      className="group/new flex h-9 items-center gap-2 rounded-md border border-line-strong bg-raised px-2.5 text-[13px] font-medium text-ink no-underline shadow-sm transition-colors hover:bg-surface-muted pointer-coarse:min-h-11"
    >
      <SquarePen size={15} aria-hidden className="shrink-0" />
      <span className="flex-1">{t("ask.newDiscussion")}</span>
      <kbd aria-hidden className="hidden font-sans text-[11px] text-ink-muted group-hover/new:inline group-focus-visible/new:inline pointer-coarse:hidden">
        {keys}
      </kbd>
    </Link>
  );
}

/**
 * The person's discussions (S63-55, made light by S63-90): New discussion, search, filters, then one line per
 * discussion (its title and how long ago), its actions in a "⋯" menu shown on hover, on focus and on a touch
 * screen; the open one is marked by its background. Assistants is a discreet link at the foot.
 */
export function DiscussionSidebar({ selected, onNavigate }: { selected?: string; onNavigate?: () => void }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [view, setView] = useState<DiscussionView>("all");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const wait = setTimeout(() => setQ(text), 250);
    return () => clearTimeout(wait);
  }, [text]);

  const list = useInfiniteQuery({
    queryKey: ["my-conversations", view, q],
    queryFn: ({ pageParam }) => assistantsApi.myConversations({ ...filterOf(view, q), cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.meta.has_more ? (page.meta.next_cursor ?? undefined) : undefined),
  });
  const refresh = () => client.invalidateQueries({ queryKey: ["my-conversations"] });
  const items = (list.data?.pages ?? []).flatMap((page) => page.items);

  return (
    <nav aria-label={t("ask.discussions")} className="flex h-full min-h-0 flex-col gap-3">
      <div className="space-y-2">
        <NewDiscussionLink onNavigate={onNavigate} />
        <div className="relative">
          <Search size={14} aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-ink-subtle" />
          <Input
            type="search"
            aria-label={t("ask.search")}
            placeholder={t("ask.searchShort")}
            value={text}
            onChange={(event) => setText(event.target.value)}
            className="w-full border-line bg-surface pl-8"
          />
        </div>
        {/* No "All": a filter pressed again lets go, and the whole list is back. One line in either language (the
            labels are short; a narrower list scrolls the row sideways rather than wrapping one toggle alone). */}
        <div role="group" aria-label={t("ask.filters")} data-testid="discussion-filters" className="flex flex-nowrap gap-0.5 overflow-x-auto">
          {FILTERS.filter((f) => f !== "all").map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={view === f}
              onClick={() => setView(view === f ? "all" : f)}
              className={cn(
                "shrink-0 rounded-pill px-1.5 py-0.5 text-xs whitespace-nowrap transition-colors pointer-coarse:min-h-11",
                view === f ? "bg-surface-sunken font-medium text-ink" : "text-ink-muted hover:bg-surface-muted hover:text-ink",
              )}
            >
              {t(`ask.filter.${f}`)}
            </button>
          ))}
        </div>
      </div>
      <div className="-mx-1 min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain px-1 pb-2">
        {list.isError && (
          <p role="alert" className="px-2 text-xs text-failed-ink">
            {t("ask.listFailed")}
          </p>
        )}
        {list.data && items.length === 0 && (
          <p className="px-2 text-xs text-ink-muted">{q || view !== "all" ? t("ask.noMatch") : t("ask.noDiscussion")}</p>
        )}
        {BUCKETS.map((bucket) => {
          const rows = items.filter((row) => bucketOf(row) === bucket);
          if (rows.length === 0) return null;
          return (
            <section key={bucket} aria-label={t(`ask.group.${bucket}`)}>
              <h2 className="px-2 pb-1 text-[11px] font-medium text-ink-muted">{t(`ask.group.${bucket}`)}</h2>
              <ul className="space-y-px">
                {rows.map((row) => (
                  <DiscussionRow key={row.id} row={row} active={row.id === selected} onChanged={refresh} onNavigate={onNavigate} />
                ))}
              </ul>
            </section>
          );
        })}
        {list.hasNextPage && (
          <button
            type="button"
            onClick={() => void list.fetchNextPage()}
            disabled={list.isFetchingNextPage}
            className="w-full rounded-md px-2 py-1 text-left text-xs text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-40"
          >
            {t("ask.loadMore")}
          </button>
        )}
      </div>
      <div className="border-t border-line pt-2">
        <Link href="/assistants" onClick={onNavigate} className="rounded px-2 py-1 text-xs text-ink-muted no-underline hover:text-ink">
          {t("ask.assistants")}
        </Link>
      </div>
    </nav>
  );
}

function DiscussionRow({
  row,
  active,
  onChanged,
  onNavigate,
}: {
  row: ConversationSummary;
  active: boolean;
  onChanged: () => void;
  onNavigate?: () => void;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const [renaming, setRenaming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [title, setTitle] = useState(row.title ?? "");
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  // Escape cancels: the blur that follows must not save what was being typed.
  const dropped = useRef(false);
  useEffect(() => {
    if (renaming) field.current?.focus();
  }, [renaming]);
  const pin = useMutation({
    mutationFn: () => assistantsApi.updateConversation(row.id, { pinned: !row.pinned }),
    onSuccess: onChanged,
  });
  const rename = useMutation({
    mutationFn: (next: string) => assistantsApi.updateConversation(row.id, { title: next }),
    onSuccess: () => {
      setRenaming(false);
      setError(null);
      onChanged();
    },
    onError: (cause) => setError(cause instanceof Error ? cause.message : t("ask.renameFailed")),
  });
  const waiting = row.needs_ok ?? (row.pending_proposals ?? 0) > 0;
  const left = row.retention_days_left;
  const expiring = left !== null && left !== undefined && left <= EXPIRY_SHOWN_DAYS;
  const name = row.title ?? t("ask.untitled");

  function startRenaming() {
    dropped.current = false;
    setTitle(row.title ?? "");
    setError(null);
    setRenaming(true);
  }

  function save(fromBlur = false) {
    if (dropped.current || rename.isPending) return;
    const next = title.trim();
    if (!next) {
      if (fromBlur) return setRenaming(false);
      return setError(t("ask.renameEmpty"));
    }
    if (next === (row.title ?? "")) return setRenaming(false);
    rename.mutate(next);
  }

  if (renaming) {
    return (
      <li className="px-1 py-0.5" data-testid="discussion-row">
        <Input
          aria-label={t("ask.renameLabel")}
          value={title}
          maxLength={200}
          ref={field}
          disabled={rename.isPending}
          onChange={(event) => setTitle(event.target.value)}
          onBlur={() => save(true)}
          onKeyDown={(event) => {
            if (event.key === "Enter") save();
            if (event.key === "Escape") {
              dropped.current = true;
              setRenaming(false);
            }
          }}
          className="h-7 w-full"
        />
        {error && (
          <p role="alert" className="px-1 pt-1 text-xs text-failed-ink">
            {error}
          </p>
        )}
      </li>
    );
  }

  return (
    <li
      data-testid="discussion-row"
      data-active={active || undefined}
      className={cn(
        "group relative flex items-center gap-1.5 rounded-md pr-1 pl-2 text-[13px] transition-colors",
        active ? "bg-surface-sunken font-medium text-ink" : "text-ink hover:bg-surface-muted",
      )}
    >
      {row.pinned && <Pin size={12} aria-hidden className="shrink-0 text-ink-subtle" />}
      <Link
        href={`/ask/${encodeURIComponent(row.id)}`}
        aria-current={active ? "page" : undefined}
        title={row.scope_name ? `${name} · ${row.scope_name}` : name}
        onClick={onNavigate}
        className="min-w-0 flex-1 truncate py-1.5 text-inherit no-underline after:absolute after:inset-0 after:rounded-md focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-focus pointer-coarse:py-3"
      >
        <span data-verbatim>{name}</span>
      </Link>
      {waiting && (
        <>
          <span aria-hidden title={t("ask.needsOk")} className="size-1.5 shrink-0 rounded-full bg-waiting" />
          <span className="sr-only">{t("ask.needsOk")}</span>
        </>
      )}
      {(row.followed_waiting ?? 0) > 0 && (
        <>
          <span aria-hidden title={t("ask.followed.waiting")} className="size-1.5 shrink-0 rounded-full bg-warn" />
          <span className="sr-only">{t("ask.followed.waiting")}</span>
        </>
      )}
      {(row.followed_changed ?? 0) > 0 && (
        <>
          <span aria-hidden title={t("ask.followed.changed")} className="size-1.5 shrink-0 rounded-full bg-info" />
          <span className="sr-only">{t("ask.followed.changed")}</span>
        </>
      )}
      {/* With a mouse the age gives way to the "⋯" that hovers over it; on touch the "⋯" sits beside it, so the age
          and the expiry warning stay in sight whatever has the focus (`visible!` outranks the hover and focus rules).
          An expiry warning never gives way: the "⋯" sits beside it on every pointer, the open discussion included,
          since that is the one a person is about to lose. Only a plain age is hidden on the open row. */}
      <span
        data-testid="discussion-age"
        className={cn(
          "pointer-events-none shrink-0 text-[11px] tabular-nums text-ink-muted",
          !expiring &&
            "group-focus-within:invisible group-hover:invisible group-has-[[aria-expanded=true]]:invisible pointer-coarse:visible!",
          !expiring && active && "invisible",
        )}
      >
        {expiring ? (
          <span title={t("ask.expiresInLong", { n: left })}>{t("ask.expiresIn", { n: left })}</span>
        ) : (
          <time dateTime={row.last_activity_at} title={relative(row.last_activity_at)}>
            {shortAge(t, row.last_activity_at)}
          </time>
        )}
      </span>
      <Menu
        label={t("ask.rowActions", { title: name })}
        icon={MoreHorizontal}
        className={cn(
          "absolute top-1/2 right-1 z-10 -translate-y-1/2 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 has-[[aria-expanded=true]]:opacity-100 pointer-coarse:static pointer-coarse:translate-y-0 pointer-coarse:opacity-100",
          expiring && "static translate-y-0",
          active && "opacity-100",
        )}
        items={[
          {
            key: "pin",
            label: row.pinned ? t("ask.unpin") : t("ask.pin"),
            icon: row.pinned ? PinOff : Pin,
            onSelect: () => pin.mutate(),
          },
          { key: "rename", label: t("ask.rename"), icon: Pencil, onSelect: startRenaming },
          { key: "delete", label: t("ask.delete"), icon: Trash2, danger: true, onSelect: () => setDeleting(true) },
        ]}
      />
      <ConfirmDialog
        open={deleting}
        title={t("ask.deleteTitle")}
        confirm={t("ask.delete")}
        cancel={t("ask.cancel")}
        action={() => assistantsApi.deleteConversation(row.id)}
        failed={t("ask.deleteFailed")}
        onClose={() => setDeleting(false)}
        onDone={() => {
          onChanged();
          // The open thread is gone with its discussion: leave it rather than poll a 404.
          if (active) router.push("/ask");
        }}
      >
        <p data-verbatim className="mb-1 truncate font-medium text-ink">
          {name}
        </p>
        <p>{t("ask.deleteBody")}</p>
      </ConfirmDialog>
    </li>
  );
}
