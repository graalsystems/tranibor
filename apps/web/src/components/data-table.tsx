// SPDX-License-Identifier: Apache-2.0
"use client";

import { ArrowDown, ArrowUp, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import {
  buttonClasses,
  Empty,
  Input,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";

/** One column of a list: its header, how a row fills its cell, and how it sorts. */
export interface DataColumn<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** The value the column sorts on; without one, its header does not sort. */
  sortValue?: (row: T) => string | number | null | undefined;
  align?: "left" | "right";
  className?: string;
}

/** A gesture on the selected rows (delete, revoke…): shown above the table once a row is ticked. */
export interface BulkAction<T> {
  key: string;
  label: ReactNode;
  /** Runs the gesture; `reason` is what the confirmation asked for, when it asks one. */
  run: (rows: T[], reason?: string) => void | Promise<void>;
  tone?: "default" | "danger";
  /** Refuses the gesture for this selection (a row it does not apply to). */
  disabled?: (rows: T[]) => boolean;
  /**
   * A destructive gesture asks first (ADR 0034, ADR 0265): what it will do to these rows, shown above
   * the table with a button that runs it. An error the gesture throws stays shown there.
   */
  confirm?: (rows: T[]) => ReactNode;
  /** The label of that button: the verb, or the verb said of these rows. Defaults to `label` when it is text. */
  confirmLabel?: string | ((rows: T[]) => string);
  /** A reason the confirmation asks for (stopping work, ADR 0142 §3), handed to `run`. */
  reason?: {
    label: string;
    required?: boolean;
    maxLength?: number;
    /** What the field accepts (a word typed out to confirm): the gesture waits for it. */
    accepts?: (text: string) => boolean;
  };
}

export interface DataTableProps<T> {
  rows: readonly T[];
  columns: readonly DataColumn<T>[];
  rowKey: (row: T) => string;
  /** The text a row is found by; without it, no search box. */
  searchText?: (row: T) => string;
  searchPlaceholder?: string;
  /**
   * The page a row opens: the whole row is clickable, its first cell a link. A row it answers nothing
   * for (a workflow whose page a console route took) opens nothing.
   */
  rowHref?: (row: T) => string | null | undefined;
  bulkActions?: readonly BulkAction<T>[];
  /** The dedicated creation page (rule A of the console's lists, ADR 0265). */
  createHref?: string;
  createLabel?: ReactNode;
  /** Extra controls next to the search box (a filter, an export). */
  toolbar?: ReactNode;
  pageSize?: number;
  /** What an empty list says, and what a search that finds nothing says. */
  empty?: ReactNode;
  caption?: string;
  initialSort?: { key: string; direction: "asc" | "desc" };
  /** A `data-testid` for the table, and one per row: what a page's tests and its e2e find it by. */
  testId?: string;
  rowTestId?: (row: T) => string;
  /**
   * The server holds more rows than were given (a list the API pages by cursor, ADR 0206): Next on the
   * last page loads the server's next page and moves to it, the range says "of N+", and a search says
   * it covers the rows loaded so far.
   */
  more?: ServerMore;
}

/** What a list the server pages says about the rows it has not sent yet. */
export interface ServerMore {
  hasMore: boolean;
  loading?: boolean;
  load: () => unknown;
}

/** Rows found by every word of the query, in any order and any case. */
export function matchRows<T>(
  rows: readonly T[],
  query: string,
  text?: (row: T) => string,
): T[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!text || words.length === 0) return [...rows];
  return rows.filter((row) => {
    const haystack = text(row).toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
}

/** Rows sorted on a column's value; an absent value sorts last whichever the direction. */
export function sortRows<T>(
  rows: readonly T[],
  value: (row: T) => string | number | null | undefined,
  direction: "asc" | "desc",
): T[] {
  const sign = direction === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const left = value(a);
    const right = value(b);
    if (left == null || left === "") return right == null || right === "" ? 0 : 1;
    if (right == null || right === "") return -1;
    if (typeof left === "number" && typeof right === "number")
      return (left - right) * sign;
    return String(left).localeCompare(String(right), undefined, {
      numeric: true,
      sensitivity: "base",
    }) * sign;
  });
}

const INTERACTIVE = "a, button, input, select, textarea, label, [role=menu]";

/**
 * The console's list (ADR 0265): a table with a search box, pages, a tick per row with the gestures
 * that act on several rows at once above it, and a Create button that opens a page of its own. A row
 * opens its item's page on a click anywhere outside its controls; the keyboard reaches it through
 * the link of its first cell.
 */
export function DataTable<T>({
  rows,
  columns,
  rowKey,
  searchText,
  searchPlaceholder,
  rowHref,
  bulkActions,
  createHref,
  createLabel,
  toolbar,
  pageSize = 25,
  empty,
  caption,
  initialSort,
  testId,
  rowTestId,
  more,
}: DataTableProps<T>) {
  const { t } = useMessages();
  const router = useRouter();
  const searchId = useId();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState(initialSort ?? null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [running, setRunning] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<BulkAction<T> | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const refocus = useRef(false);
  // Once the cancelled confirmation is gone and its button enabled again, the focus goes back to it.
  useEffect(() => {
    if (confirming !== null || !refocus.current) return;
    refocus.current = false;
    opener.current?.focus();
  }, [confirming]);

  const found = useMemo(() => {
    const matched = matchRows(rows, query, searchText);
    if (!sort) return matched;
    const column = columns.find((c) => c.key === sort.key);
    return column?.sortValue
      ? sortRows(matched, column.sortValue, sort.direction)
      : matched;
  }, [rows, query, searchText, sort, columns]);

  const pages = Math.max(1, Math.ceil(found.length / pageSize));
  const current = Math.min(page, pages - 1);
  const visible = found.slice(current * pageSize, (current + 1) * pageSize);
  // A row that left the list (deleted, filtered out by a refresh) is no longer selected.
  const present = new Set(rows.map(rowKey));
  const chosen = rows.filter((row) => selected.has(rowKey(row)));
  const selectable = Boolean(bulkActions?.length);
  const allVisibleTicked =
    visible.length > 0 && visible.every((row) => selected.has(rowKey(row)));

  function toggle(key: string) {
    setSelected((before) => {
      const next = new Set([...before].filter((k) => present.has(k)));
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  function toggleVisible() {
    setSelected((before) => {
      const next = new Set([...before].filter((k) => present.has(k)));
      for (const row of visible) {
        if (allVisibleTicked) next.delete(rowKey(row));
        else next.add(rowKey(row));
      }
      return next;
    });
  }
  // Once a gesture has finished, only the rows it acted on are unticked: the refreshed rows may show
  // before it resolves, and a row ticked in between keeps its tick (#2909).
  function untick(done: readonly T[]) {
    const keys = new Set(done.map(rowKey));
    setSelected((before) => new Set([...before].filter((k) => !keys.has(k))));
  }
  async function runAction(action: BulkAction<T>) {
    setRunning(action.key);
    const acted = chosen;
    try {
      await action.run(acted);
      untick(acted);
    } finally {
      setRunning(null);
    }
  }
  function onSort(column: DataColumn<T>) {
    if (!column.sortValue) return;
    setSort((before) =>
      before?.key === column.key
        ? { key: column.key, direction: before.direction === "asc" ? "desc" : "asc" }
        : { key: column.key, direction: "asc" },
    );
  }
  function open(event: MouseEvent<HTMLTableRowElement>, row: T) {
    const href = rowHref?.(row);
    if (!href) return;
    if ((event.target as HTMLElement).closest(INTERACTIVE)) return;
    if (window.getSelection()?.toString()) return;
    if (event.metaKey || event.ctrlKey) window.open(href, "_blank");
    else router.push(href);
  }
  function onSearch(value: string) {
    setQuery(value);
    setPage(0);
  }
  function onSearchKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") onSearch("");
  }

  const unread = Boolean(more?.hasMore);
  const onLastPage = current >= pages - 1;
  function next() {
    // On the last page of what was loaded, the next page is the server's: ask for it, then show it.
    if (onLastPage && unread) void more?.load();
    setPage(current + 1);
  }

  const from = found.length === 0 ? 0 : current * pageSize + 1;
  const to = Math.min(found.length, (current + 1) * pageSize);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {searchText && (
          <div className="relative min-w-56 flex-1 sm:max-w-sm">
            <label htmlFor={searchId} className="sr-only">
              {t("dataTable.search")}
            </label>
            <Search
              aria-hidden
              className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-ink-subtle"
            />
            <Input
              id={searchId}
              type="search"
              value={query}
              onChange={(event) => onSearch(event.target.value)}
              onKeyDown={onSearchKey}
              placeholder={searchPlaceholder ?? t("dataTable.search")}
              className="pl-8"
            />
          </div>
        )}
        {toolbar}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {selectable && chosen.length > 0 && (
            <span className="text-xs text-ink-muted" aria-live="polite">
              {t("dataTable.selected", { n: chosen.length })}
            </span>
          )}
          {bulkActions?.map((action) => (
            <button
              key={action.key}
              type="button"
              onClick={(event) => {
                if (!action.confirm) return void runAction(action);
                // Cancelling gives the focus back to the button that asked (ADR 0034).
                opener.current = event.currentTarget;
                setConfirming(action);
              }}
              disabled={
                chosen.length === 0 ||
                running !== null ||
                confirming !== null ||
                Boolean(action.disabled?.(chosen))
              }
              className={buttonClasses(
                action.tone === "danger" ? "danger" : "secondary",
                "md",
              )}
            >
              {action.label}
            </button>
          ))}
          {createHref && (
            <Link href={createHref} className={buttonClasses("accent", "md")}>
              <Plus aria-hidden className="size-3.5" />
              {createLabel ?? t("dataTable.create")}
            </Link>
          )}
        </div>
      </div>

      {confirming?.confirm && chosen.length > 0 && (
        <Confirmation
          question={confirming.confirm(chosen)}
          confirmer={
            (typeof confirming.confirmLabel === "function"
              ? confirming.confirmLabel(chosen)
              : confirming.confirmLabel) ??
            (typeof confirming.label === "string"
              ? confirming.label
              : t("dataTable.confirm"))
          }
          ton={confirming.tone === "danger" ? "danger" : "primary"}
          reason={confirming.reason}
          action={async (reason) => {
            const acted = chosen;
            await confirming.run(acted, confirming.reason ? reason : undefined);
            untick(acted);
          }}
          onDone={() => setConfirming(null)}
          onAnnuler={() => {
            setConfirming(null);
            refocus.current = true;
          }}
        />
      )}

      {rows.length === 0 ? (
        <Empty>{empty ?? t("dataTable.empty")}</Empty>
      ) : (
        <Table aria-label={caption} data-testid={testId}>
          <THead>
            <tr>
              {selectable && (
                <TH className="w-8">
                  <input
                    type="checkbox"
                    aria-label={t("dataTable.selectPage")}
                    checked={allVisibleTicked}
                    onChange={toggleVisible}
                    className="size-4 accent-[var(--tranibor-accent)] align-middle"
                  />
                </TH>
              )}
              {columns.map((column) => {
                const sorted = sort?.key === column.key ? sort.direction : null;
                return (
                  <TH
                    key={column.key}
                    align={column.align}
                    className={column.className}
                    aria-sort={
                      sorted === "asc"
                        ? "ascending"
                        : sorted === "desc"
                          ? "descending"
                          : undefined
                    }
                  >
                    {column.sortValue ? (
                      <button
                        type="button"
                        onClick={() => onSort(column)}
                        className="inline-flex items-center gap-1 hover:text-ink"
                      >
                        {column.header}
                        {sorted === "asc" && (
                          <ArrowUp aria-hidden className="size-3" />
                        )}
                        {sorted === "desc" && (
                          <ArrowDown aria-hidden className="size-3" />
                        )}
                      </button>
                    ) : (
                      column.header
                    )}
                  </TH>
                );
              })}
            </tr>
          </THead>
          <TBody>
            {visible.length === 0 ? (
              <tr>
                <TD
                  colSpan={columns.length + (selectable ? 1 : 0)}
                  className="py-6 text-center text-ink-muted"
                >
                  {t("dataTable.noMatch")}
                </TD>
              </tr>
            ) : (
              visible.map((row) => {
                const key = rowKey(row);
                const href = rowHref?.(row);
                return (
                  <TR
                    key={key}
                    interactive={Boolean(href)}
                    onClick={(event) => open(event, row)}
                    className={cn(href && "cursor-pointer")}
                    aria-selected={selectable ? selected.has(key) : undefined}
                    data-testid={rowTestId?.(row)}
                  >
                    {selectable && (
                      <TD className="w-8">
                        <input
                          type="checkbox"
                          aria-label={t("dataTable.selectRow")}
                          checked={selected.has(key)}
                          onChange={() => toggle(key)}
                          className="size-4 accent-[var(--tranibor-accent)] align-middle"
                        />
                      </TD>
                    )}
                    {columns.map((column, index) => (
                      <TD
                        key={column.key}
                        align={column.align}
                        className={column.className}
                      >
                        {index === 0 && href ? (
                          <Link
                            href={href}
                            className="font-medium text-ink no-underline hover:underline"
                          >
                            {column.cell(row)}
                          </Link>
                        ) : (
                          column.cell(row)
                        )}
                      </TD>
                    ))}
                  </TR>
                );
              })
            )}
          </TBody>
        </Table>
      )}

      {rows.length > 0 && (
        <nav
          // Named after its table: two lists on one page keep two distinct landmarks (axe landmark-unique).
          aria-label={
            caption
              ? t("dataTable.pagesOf", { caption })
              : t("dataTable.pages")
          }
          className="flex items-center justify-between gap-2 text-xs text-ink-muted"
        >
          <span>
            {t(unread ? "dataTable.rangeMore" : "dataTable.range", {
              from,
              to,
              total: found.length,
            })}
            {unread && query.trim() && (
              <span className="ml-2" data-testid="search-loaded-only">
                {t("dataTable.searchLoaded", { n: rows.length })}
              </span>
            )}
          </span>
          {(pages > 1 || unread) && (
            <span className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPage(current - 1)}
                disabled={current === 0}
                className={buttonClasses("secondary", "sm")}
              >
                {t("dataTable.previous")}
              </button>
              <span>
                {t(unread ? "dataTable.pageMore" : "dataTable.page", {
                  page: current + 1,
                  pages,
                })}
              </span>
              <button
                type="button"
                onClick={next}
                disabled={(onLastPage && !unread) || Boolean(more?.loading)}
                aria-busy={more?.loading || undefined}
                className={buttonClasses("secondary", "sm")}
              >
                {t("dataTable.next")}
              </button>
            </span>
          )}
        </nav>
      )}
    </div>
  );
}
