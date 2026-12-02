// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Pin, PinOff, Pencil } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Badge, Button, Input, buttonClasses } from "@/components/ui";
import { assistantsApi, type DiscussionFilter } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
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

/** The person's discussions: search, filters, pin, rename, delete; the thread of the open one is on the right. */
export function DiscussionSidebar({ selected }: { selected?: string }) {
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
    <nav aria-label={t("ask.discussions")} className="space-y-3">
      <Input
        type="search"
        aria-label={t("ask.search")}
        placeholder={t("ask.search")}
        value={text}
        onChange={(event) => setText(event.target.value)}
        className="w-full"
      />
      <div role="group" aria-label={t("ask.filters")} className="flex flex-wrap gap-1">
        {FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={view === f}
            className={buttonClasses(view === f ? "primary" : "secondary", "sm")}
            onClick={() => setView(f)}
          >
            {t(`ask.filter.${f}`)}
          </button>
        ))}
      </div>
      {list.isError && <p role="alert" className="text-sm text-failed-ink">{t("ask.listFailed")}</p>}
      {list.data && items.length === 0 && (
        <p className="text-sm text-ink-muted">{q || view !== "all" ? t("ask.noMatch") : t("ask.noDiscussion")}</p>
      )}
      {BUCKETS.map((bucket) => {
        const rows = items.filter((row) => bucketOf(row) === bucket);
        if (rows.length === 0) return null;
        return (
          <section key={bucket} aria-label={t(`ask.group.${bucket}`)} className="space-y-1">
            <h2 className="text-xs font-medium text-ink-muted">{t(`ask.group.${bucket}`)}</h2>
            <ul className="space-y-1">
              {rows.map((row) => (
                <DiscussionRow key={row.id} row={row} active={row.id === selected} onChanged={refresh} />
              ))}
            </ul>
          </section>
        );
      })}
      {list.hasNextPage && (
        <Button size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
          {t("ask.loadMore")}
        </Button>
      )}
    </nav>
  );
}

function DiscussionRow({ row, active, onChanged }: { row: ConversationSummary; active: boolean; onChanged: () => void }) {
  const { t } = useMessages();
  const router = useRouter();
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(row.title ?? "");
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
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
  const kept = row.retention_days_left;

  function save() {
    const next = title.trim();
    if (!next) return setError(t("ask.renameEmpty"));
    if (next === (row.title ?? "")) return setRenaming(false);
    rename.mutate(next);
  }

  return (
    <li className={cn("rounded border border-line p-2 text-sm", active && "border-accent bg-surface")} data-testid="discussion-row">
      {renaming ? (
        <div className="space-y-1">
          <Input
            aria-label={t("ask.renameLabel")}
            value={title}
            maxLength={200}
            ref={field}
            onChange={(event) => setTitle(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") save();
              if (event.key === "Escape") setRenaming(false);
            }}
            className="w-full"
          />
          {error && <p role="alert" className="text-xs text-failed-ink">{error}</p>}
          <span className="flex gap-1">
            <Button size="sm" tone="primary" onClick={save} disabled={rename.isPending}>
              {t("ask.save")}
            </Button>
            <Button size="sm" onClick={() => setRenaming(false)}>
              {t("ask.cancel")}
            </Button>
          </span>
        </div>
      ) : (
        <>
          <Link href={`/ask/${encodeURIComponent(row.id)}`} className="block truncate font-medium" aria-current={active ? "page" : undefined}>
            {row.title ?? t("ask.untitled")}
          </Link>
          <p className="flex flex-wrap items-center gap-1 text-xs text-ink-muted">
            {row.scope_name && <Badge>{row.scope_name}</Badge>}
            {waiting && <Badge tone="waiting">{t("ask.needsOk")}</Badge>}
            {(row.followed_waiting ?? 0) > 0 && <Badge tone="warn">{t("ask.followed.waiting")}</Badge>}
            {(row.followed_changed ?? 0) > 0 && <Badge tone="info">{t("ask.followed.changed")}</Badge>}
            <span>{relative(row.last_activity_at)}</span>
            {kept !== null && kept !== undefined && (
              <span>{t("ask.kept", { n: row.retention_days ?? kept })}</span>
            )}
          </p>
          <span className="mt-1 flex gap-1">
            <button
              type="button"
              aria-pressed={Boolean(row.pinned)}
              aria-label={row.pinned ? t("ask.unpin") : t("ask.pin")}
              className={buttonClasses("secondary", "sm")}
              onClick={() => pin.mutate()}
              disabled={pin.isPending}
            >
              {row.pinned ? <PinOff size={14} aria-hidden /> : <Pin size={14} aria-hidden />}
            </button>
            <Button size="sm" aria-label={t("ask.rename")} onClick={() => setRenaming(true)}>
              <Pencil size={14} aria-hidden />
            </Button>
            <ConfirmedGesture
              question={t("ask.deleteQuestion")}
              confirmer={t("ask.delete")}
              action={() => assistantsApi.deleteConversation(row.id)}
              onDone={() => {
                onChanged();
                // The open thread is gone with its discussion: leave it rather than poll a 404.
                if (active) router.push("/ask");
              }}
            >
              {t("ask.delete")}
            </ConfirmedGesture>
          </span>
        </>
      )}
    </li>
  );
}
