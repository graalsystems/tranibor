// SPDX-License-Identifier: Apache-2.0
"use client";

import { X } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type RefObject,
} from "react";
import { FIELD, Input } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useDismiss } from "@/lib/use-dismiss";

export interface ComboboxOption {
  /** What the form keeps: a slug, an e-mail, an id. */
  value: string;
  /** What people read. */
  label: string;
  /** A second way to recognise it (the slug under a name, the e-mail under a person). */
  detail?: string;
  /**
   * The option is listed and read but cannot be chosen (S106-20: a model the data forbids): it is `aria-disabled`,
   * the arrows still reach it so its `note` is read, and Enter or a press on it does nothing.
   */
  disabled?: boolean;
  /**
   * Why the option is what it is, under its name: the reason of a disabled one, in the API's own words. An option
   * that is not `disabled` may carry one too (S106-26: a model a policy in `report` mode would refuse stays
   * selectable, with its note).
   */
  note?: string;
  /** A link beside the note (opens the page the note speaks of). */
  link?: { href: string; label: string };
}

/** What `Field` hands its control, plus the name a control outside a `Field` gives itself. */
export interface ControlProps {
  id?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
  disabled?: boolean;
  placeholder?: string;
  className?: string;
}

interface SharedProps extends ControlProps {
  options: ComboboxOption[];
  /** The options are being read. */
  loading?: boolean;
  /** The options could not be read: said in the list, and a `free` field still takes what is typed. */
  failed?: boolean;
  /** The server has more matches than it sent: the person is told to type more. */
  more?: boolean;
  /** Called with what is typed when the server does the search; the options are then shown as they come. */
  onSearch?: (text: string) => void;
  /** A value the options do not hold is accepted as typed. */
  free?: boolean;
  /** What the list says of a typed value it does not hold (`free`), and when there is nothing to offer. */
  unknownHint?: string;
  emptyHint?: string;
}

export interface ComboboxProps extends SharedProps {
  value: string;
  onChange: (value: string) => void;
  /** The wording of "none" (`""`): offered first in the list, and shown when nothing is chosen. */
  emptyLabel?: string;
  /** There is always one chosen: emptying the text then changes nothing. */
  always?: boolean;
}

export interface MultiComboboxProps extends SharedProps {
  value: string[];
  onChange: (value: string[]) => void;
}

/** Lower case without accents: "helene" finds "Hélène". */
function folded(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase();
}

/** Every word typed is somewhere in the option's name, detail or value. */
export function optionMatches(option: ComboboxOption, typed: string): boolean {
  const haystack = folded(`${option.label} ${option.detail ?? ""} ${option.value}`);
  return folded(typed)
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

/** The option a typed text names outright, by its value or by its name. */
function named(options: ComboboxOption[], text: string): ComboboxOption | undefined {
  const wanted = folded(text.trim());
  if (!wanted) return undefined;
  return (
    options.find((o) => folded(o.value) === wanted) ??
    options.find((o) => folded(o.label) === wanted)
  );
}

interface Row extends ComboboxOption {
  /** The row that keeps what is typed as it is. */
  typed?: boolean;
}

/**
 * The input and its list (the ARIA combobox pattern): the arrows move, Enter chooses, Escape closes the list
 * and only the list. The focus never leaves the input, so a press on a row does not blur it.
 */
function useComboboxList({
  root,
  rows,
  searching,
  onChoose,
}: {
  /** The field with its list: a press outside closes the list. */
  root: RefObject<HTMLDivElement | null>;
  rows: Row[];
  /** Something is typed: the first match is then where Enter goes. */
  searching: boolean;
  onChoose: (row: Row) => void;
}) {
  const [open, setOpen] = useState(false);
  const [moved, setMoved] = useState<{ list: string; index: number } | null>(null);
  const listId = useId();
  const close = useCallback(() => setOpen(false), []);
  useDismiss(open, root, close);
  // A surface around the field (a confirmation, a drawer) must not take the Escape that closes the list.
  useEffect(() => {
    const element = root.current;
    if (!open || !element) return;
    const keep = (event: KeyboardEvent) => {
      if (event.key === "Escape") event.stopPropagation();
    };
    element.addEventListener("keydown", keep, true);
    return () => element.removeEventListener("keydown", keep, true);
  }, [open, root]);

  const list = rows.map((r) => r.value).join("|");
  const at = moved?.list === list ? moved.index : searching && rows.length > 0 ? 0 : -1;
  const active = open && at >= 0 ? rows[Math.min(at, rows.length - 1)] : undefined;
  const activeId = active ? `${listId}-${rows.indexOf(active)}` : undefined;
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId]);

  /** True when the key was the list's: the field then does nothing more with it. */
  function onKeyDown(event: ReactKeyboardEvent): boolean {
    if (event.nativeEvent.isComposing) return false;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) setOpen(true);
      else if (rows.length) {
        const step = event.key === "ArrowDown" ? 1 : -1;
        const from = at < 0 && step < 0 ? 0 : at;
        setMoved({ list, index: (from + step + rows.length) % rows.length });
      }
      return true;
    }
    if (event.key === "Enter" && active) {
      event.preventDefault();
      onChoose(active);
      return true;
    }
    return false;
  }
  return {
    open,
    setOpen,
    close,
    listId,
    active,
    activeId,
    onKeyDown,
    hover: (index: number) => setMoved({ list, index }),
  };
}

type List = ReturnType<typeof useComboboxList>;

function Options({
  list,
  rows,
  chosen,
  loading,
  failed,
  more,
  emptyHint,
  onChoose,
}: {
  list: List;
  rows: Row[];
  chosen: string[];
  loading?: boolean;
  failed?: boolean;
  more?: boolean;
  emptyHint?: string;
  onChoose: (row: Row) => void;
}) {
  const { t } = useMessages();
  const nothing = rows.length === 0 && !loading && !failed;
  return (
    <div
      role="presentation"
      className="raised absolute inset-x-0 top-full z-40 mt-1 max-h-64 min-w-56 overflow-y-auto rounded-md border border-line p-1 text-left shadow-raised"
      // A press here keeps the focus in the input; a surrounding <label> does not hear the click either.
      onMouseDown={(event) => event.preventDefault()}
    >
      <div id={list.listId} role="listbox" aria-label={t("partsA.picker.suggestions")}>
        {rows.map((row, index) => (
          <div
            key={row.typed ? "typed" : `option:${row.value}`}
            id={`${list.listId}-${index}`}
            role="option"
            data-value={row.value}
            tabIndex={-1}
            aria-selected={chosen.includes(row.value)}
            aria-disabled={row.disabled || undefined}
            aria-describedby={row.note ? `${list.listId}-${index}-note` : undefined}
            data-active={row === list.active || undefined}
            onMouseMove={() => list.hover(index)}
            onClick={(event) => {
              // A disabled row chooses nothing, and leaves its link to work.
              if (row.disabled) return;
              event.preventDefault();
              onChoose(row);
            }}
            onKeyDown={(event) => event.key === "Enter" && !row.disabled && onChoose(row)}
            className={cn(
              "flex min-h-8 flex-col justify-center rounded px-2 py-1 text-[13px] text-ink aria-selected:font-medium data-active:bg-primary-subtle pointer-coarse:min-h-11",
              row.disabled ? "cursor-not-allowed text-ink-muted" : "cursor-pointer",
            )}
          >
            <span className="truncate" data-verbatim={row.typed ? undefined : true}>
              {row.label}
            </span>
            {row.detail && (
              <span className="truncate text-xs font-normal text-ink-muted" data-verbatim={row.typed ? undefined : true}>
                {row.detail}
              </span>
            )}
            {row.note && (
              <span id={`${list.listId}-${index}-note`} className="text-xs font-normal text-ink-muted">
                {row.note}
                {row.link && (
                  <>
                    {" "}
                    <a href={row.link.href} className="underline">
                      {row.link.label}
                    </a>
                  </>
                )}
              </span>
            )}
          </div>
        ))}
      </div>
      <div role="status" className="text-xs text-ink-muted">
        {loading && <p className="px-2 py-1.5">{t("partsA.picker.loading")}</p>}
        {failed && <p className="px-2 py-1.5">{t("partsA.picker.failed")}</p>}
        {nothing && <p className="px-2 py-1.5">{emptyHint ?? t("partsA.picker.nothing")}</p>}
        {more && <p className="px-2 py-1.5">{t("partsA.picker.more")}</p>}
      </div>
    </div>
  );
}

/** The rows of a list: the options that match, then, when the field is free, what is typed as it is. */
function useRows(
  { options, onSearch, free, unknownHint }: Pick<SharedProps, "options" | "onSearch" | "free" | "unknownHint">,
  typed: string,
  hidden: string[],
): Row[] {
  const { t } = useMessages();
  return useMemo(() => {
    const text = typed.trim();
    const rows: Row[] = options.filter(
      (o) => !hidden.includes(o.value) && (!text || onSearch !== undefined || optionMatches(o, text)),
    );
    if (free && text && !named(options, text) && !hidden.includes(text))
      rows.push({ value: text, label: t("partsA.picker.useTyped", { text }), detail: unknownHint, typed: true });
    return rows;
  }, [options, typed, hidden, onSearch, free, unknownHint, t]);
}

const NONE: string[] = [];

/**
 * One value chosen with autocompletion. A field that is not `free` only ever holds an option: text that names
 * none is dropped when the focus leaves. A `free` one holds what is typed at once, like a plain input, so a
 * form around it never waits for the list.
 */
export function Combobox({
  value,
  onChange,
  emptyLabel,
  always,
  options,
  loading,
  failed,
  more,
  onSearch,
  free,
  unknownHint,
  emptyHint,
  className,
  placeholder,
  ...control
}: ComboboxProps) {
  const root = useRef<HTMLDivElement>(null);
  const [typed, setTyped] = useState<string | null>(null);
  // The server's list changes with the search: the name of the option chosen is kept beside it.
  const [last, setLast] = useState<ComboboxOption | null>(null);
  const chosen = options.find((o) => o.value === value) ?? (last?.value === value ? last : undefined);
  const shown = value === "" ? (emptyLabel ?? "") : free ? value : (chosen?.label ?? value);
  const searched = typed ?? "";
  const found = useRows({ options, onSearch, free, unknownHint }, searched, NONE);
  const rows = useMemo(
    () => (emptyLabel !== undefined && !searched.trim() ? [{ value: "", label: emptyLabel }, ...found] : found),
    [emptyLabel, searched, found],
  );

  function choose(row: Row) {
    if (row.disabled) return;
    setLast(row.typed ? null : row);
    if (row.value !== value) onChange(row.value);
    setTyped(null);
    onSearch?.("");
    list.close();
  }
  const list = useComboboxList({ root, rows, searching: searched.trim() !== "", onChoose: choose });

  function leave() {
    list.close();
    if (typed === null) return;
    const match = named(options, typed);
    if (match && !match.disabled) {
      choose(match);
      return;
    }
    // Emptied and left: nothing is chosen any more.
    if (typed.trim() === "" && !always && value !== "") onChange("");
    setTyped(null);
    onSearch?.("");
  }
  return (
    <div ref={root} className={cn("relative min-w-0", className)}>
      <Input
        {...control}
        type="text"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        aria-expanded={list.open}
        aria-controls={list.listId}
        aria-autocomplete="list"
        aria-activedescendant={list.activeId}
        placeholder={placeholder}
        className="truncate"
        value={typed ?? shown}
        onClick={() => list.setOpen(true)}
        onFocus={(event) => event.target.select()}
        onBlur={leave}
        onChange={(event) => {
          const text = event.target.value;
          setTyped(text);
          list.setOpen(true);
          onSearch?.(text);
          if (free) onChange(text.trim());
        }}
        onKeyDown={(event) => void list.onKeyDown(event)}
      />
      {list.open && !control.disabled && (
        <Options
          list={list}
          rows={rows}
          chosen={[value]}
          loading={loading}
          failed={failed}
          more={more}
          emptyHint={searched.trim() ? undefined : emptyHint}
          onChoose={choose}
        />
      )}
    </div>
  );
}

/**
 * Several values chosen with autocompletion, each a chip. Enter, a comma or leaving the field keeps what is
 * typed when it names an option, or when the field is `free`; Backspace in an empty field takes back the last.
 */
export function MultiCombobox({
  value,
  onChange,
  options,
  loading,
  failed,
  more,
  onSearch,
  free,
  unknownHint,
  emptyHint,
  className,
  placeholder,
  ...control
}: MultiComboboxProps) {
  const { t } = useMessages();
  const [typed, setTyped] = useState("");
  const [names, setNames] = useState<Record<string, string>>({});
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const rows = useRows({ options, onSearch, free, unknownHint }, typed, value);

  function search(text: string) {
    setTyped(text);
    onSearch?.(text);
  }
  function add(added: string[]) {
    const next = [...new Set([...value, ...added])];
    if (next.length !== value.length) onChange(next);
  }
  function choose(row: Row) {
    if (row.disabled) return;
    if (!row.typed) setNames((known) => ({ ...known, [row.value]: row.label }));
    add([row.value]);
    search("");
    // Closed on each choice: left open, the list would cover the button that saves the form below it.
    list.close();
  }
  const list = useComboboxList({ root, rows, searching: typed.trim() !== "", onChoose: choose });

  /** The values a text names, one per comma; what names nothing is dropped, unless the field is free. */
  function keep(text: string) {
    add(
      text
        .split(",")
        .map((part) => named(options, part)?.value ?? (free ? part.trim() : ""))
        .filter(Boolean),
    );
    search("");
    list.close();
  }
  const nameOf = (slug: string) => options.find((o) => o.value === slug)?.label ?? names[slug] ?? slug;
  return (
    <div ref={root} className={cn("relative min-w-0", className)}>
      {/* A press beside the chips lands in the input, as in any text field. */}
      <div
        role="presentation"
        className={cn(
          FIELD,
          "flex min-h-8 flex-wrap items-center gap-1 py-0.5 focus-within:border-primary",
          control.disabled && "cursor-not-allowed bg-surface-sunken",
          control["aria-invalid"] && "border-danger",
        )}
        onMouseDown={(event) => {
          if (event.target !== event.currentTarget) return;
          event.preventDefault();
          input.current?.focus();
          list.setOpen(true);
        }}
      >
        {value.map((slug) => (
          <span
            key={slug}
            title={slug}
            data-testid="picked"
            data-value={slug}
            className="inline-flex max-w-full items-center gap-1 rounded bg-surface-sunken px-1.5 text-xs leading-5 text-ink"
          >
            <span className="truncate" data-verbatim>
              {nameOf(slug)}
            </span>
            <button
              type="button"
              disabled={control.disabled}
              aria-label={t("partsA.picker.remove", { name: nameOf(slug) })}
              className="shrink-0 rounded text-ink-muted hover:text-ink"
              onClick={(event) => {
                event.preventDefault();
                onChange(value.filter((other) => other !== slug));
                input.current?.focus();
              }}
            >
              <X aria-hidden className="size-3" />
            </button>
          </span>
        ))}
        <Input
          {...control}
          ref={input}
          type="text"
          role="combobox"
          autoComplete="off"
          spellCheck={false}
          aria-expanded={list.open}
          aria-controls={list.listId}
          aria-autocomplete="list"
          aria-activedescendant={list.activeId}
          placeholder={value.length === 0 ? placeholder : undefined}
          className="h-6 w-auto min-w-24 flex-1 rounded-none border-0 bg-transparent px-0 hover:border-0 focus:border-0 aria-invalid:border-0 pointer-coarse:min-h-9"
          value={typed}
          onClick={() => list.setOpen(true)}
          onBlur={() => {
            list.close();
            if (typed) keep(typed);
          }}
          onChange={(event) => {
            const text = event.target.value;
            list.setOpen(true);
            if (text.includes(",")) keep(text);
            else search(text);
          }}
          onKeyDown={(event) => {
            if (list.onKeyDown(event)) return;
            if (event.key === "Enter" && typed.trim()) {
              event.preventDefault();
              keep(typed);
            } else if (event.key === "Backspace" && typed === "" && value.length > 0) {
              onChange(value.slice(0, -1));
            }
          }}
        />
      </div>
      {list.open && !control.disabled && (
        <Options
          list={list}
          rows={rows}
          chosen={value}
          loading={loading}
          failed={failed}
          more={more}
          emptyHint={typed.trim() ? undefined : emptyHint}
          onChoose={choose}
        />
      )}
    </div>
  );
}
