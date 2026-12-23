// SPDX-License-Identifier: Apache-2.0
"use client";

import { ArrowUp, Loader2, Paperclip, Square } from "lucide-react";
import {
  useEffect,
  useId,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentType,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from "react";
import { keepsSidePanel } from "@/components/side-panel";
import { Textarea } from "@/components/ui";
import { DISCUSSION_ACCEPT } from "@/lib/discussion-files";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { Mention } from "@/lib/mentions";
import { keepUnsent, unsent } from "@/lib/unsent";
import { useMentions } from "./assist/use-mentions";
import { FileChips } from "./composer-chips";
import { Tip } from "./tip";
import { useComposerFiles, type FileSource, type TicketTarget } from "./use-composer-files";

/** The share of the window the box may take before it scrolls inside (S63-91: about 40 %). */
export const COMPOSER_MAX_SHARE = 0.4;
/** The least it may grow to, for a short window. */
export const COMPOSER_MIN_MAX_PX = 160;

/** The tallest the box grows before it scrolls inside, in pixels, for the current window. */
export function composerMaxPx(): number {
  const view = typeof window === "undefined" ? 0 : window.innerHeight;
  return Math.max(COMPOSER_MIN_MAX_PX, Math.round(view * COMPOSER_MAX_SHARE));
}

export function carriesFiles(data: DataTransfer | null): boolean {
  return !!data && Array.from(data.types ?? []).includes("Files");
}

const neverChanges = () => () => {};

/** What a page around the composer may ask of it: take files dropped or pasted elsewhere on the thread. */
export interface ComposerHandle {
  addFiles: (files: File[]) => void;
  focus: () => void;
  /** Puts back a message the API refused before its turn started, unless the person already wrote another. */
  giveBack: (text: string, mentions?: readonly Mention[]) => void;
  /** Puts a text in an empty box, for the person to send or not (ADR 0353); false when they wrote something. */
  draft: (text: string) => boolean;
  /**
   * A suggestion fills the box and never sends (ADR 0361 §3): it replaces an empty box or a suggestion left as it
   * was, and otherwise goes on a new line under what the person wrote.
   */
  suggest: (text: string) => void;
  /** Writes `@` at the cursor, which opens the list of what may be named; nothing in a box without `assist`. */
  mention: () => void;
}

/** What travels with a message besides its text. */
export interface ComposerSendOptions {
  /** The ids of the discussion's files the message is about (S63-70). */
  files: string[];
  /** Those of `files` that are images (S63-93), shown with the message on its way. */
  images: string[];
  /** The objects the text names with `@` (ADR 0361 §4); absent when none. */
  mentions?: Mention[];
}

/** The text being written, as an `assist` sees it. */
export interface ComposerBox {
  text: string;
  /** Where the cursor is: the start of the selection. */
  caret: number;
  /** Writes `insert` over `[start, end)`, and leaves the cursor after it. */
  replaceRange: (start: number, end: number, insert: string) => void;
  /** Keeps an object the text is about to name; false when the message already names as many as it may. */
  addMention: (mention: Mention) => boolean;
  /** The box's Research switch, when it has one. */
  research?: { on: boolean; onChange: (on: boolean) => void };
  /** The person is in the text. */
  focused: boolean;
  /** The objects the text names already. */
  named: readonly Mention[];
  /** The list the assist shows, for the text field to announce; null when it shows none. */
  describe: (list: ComposerList | null) => void;
}

export interface ComposerList {
  id: string;
  /** The id of the option the arrows are on. */
  active?: string;
}

/** What an `assist` answers to: true when the key was its own, so the box neither types it nor sends on it. */
export interface ComposerAssistHandle {
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => boolean;
}

/**
 * The box a person writes in (S63-91), the same on the Ask home and in a discussion (ADR 0361 §1): one rounded box with the text, the attached files as chips, a paperclip,
 * the discussion's own controls (`tools`: the effort chip, and a slot for more) and a round Send button. Enter
 * sends, Shift+Enter starts a new line (and Enter while an input method is composing, or on an empty box, does
 * nothing); the hint is the Send button's tooltip and the box's description for a screen reader. The box grows
 * with what is written up to about 40 % of the window (`composerMaxPx`), then scrolls inside. `sticky` keeps it
 * at the bottom of the scrolling area, over a fade. While a turn runs the box stays editable but Send becomes
 * Stop. A page passes `ref` to hand it files dropped or pasted anywhere on the thread.
 */
export function Composer({
  onSend,
  files,
  onStop,
  busy = false,
  initial = "",
  kept,
  focusOnMount = false,
  sendLabel,
  onCancel,
  hint = true,
  sticky = false,
  variant = "thread",
  glow = false,
  locked = false,
  keepWhileSending = false,
  assist: Assist,
  initialMentions,
  research,
  placeholder,
  tools,
  above,
  ref,
}: {
  /**
   * `options` comes with a discussion's `files`. A promise that resolves to false says the message did not go (the
   * API refused it before its turn started): the box gets it back.
   */
  onSend: (text: string, options?: ComposerSendOptions) => void | boolean | Promise<boolean | void>;
  /**
   * Present: the box takes files (drop, paste, a button): for this discussion, with the ticket it may also copy
   * them to, or `pending` ones the page holds until there is a discussion.
   */
  files?: { conversation: string; ticket: TicketTarget | null } | { pending: FileSource };
  onStop?: () => void;
  busy?: boolean;
  initial?: string;
  /** Where what is typed and not sent is kept for the tab (`lib/unsent.ts`): a discussion's id, or a start box's key. */
  kept?: string;
  focusOnMount?: boolean;
  sendLabel?: string;
  onCancel?: () => void;
  hint?: boolean;
  sticky?: boolean;
  /** `start`: the box of a discussion not opened yet, two lines tall at rest, with its own test ids. */
  variant?: "thread" | "start";
  /** A soft halo around the box: the console's home, where it is the page's centre. */
  glow?: boolean;
  /** The message is on its way and nothing else may be: no send, no file, no switch. The text stays editable. */
  locked?: boolean;
  /** The text stays in the box until `onSend` resolves, then leaves it: a page that goes elsewhere to send. */
  keepWhileSending?: boolean;
  /**
   * Drawn over the box with its text and cursor, with first refusal on its keys through `ref`: what completes the
   * text being written. Pass a component defined once, never one created while rendering.
   */
  assist?: ComponentType<ComposerBox & { ref: Ref<ComposerAssistHandle> }>;
  /** What `initial` already names (the edit of a question). */
  initialMentions?: readonly Mention[];
  /** The Research switch (S63-78): when it is on, Send starts a research job with the text instead of a turn. */
  research?: { on: boolean; onChange: (on: boolean) => void };
  /** Replaces the usual placeholder (the home's box says what Ask can be asked). */
  placeholder?: string;
  /** Controls set in the box's bottom row, after the paperclip and the Research switch: the page's own choices. */
  tools?: ReactNode;
  /** Shown just above the box, inside the sticky area: what waits for the person, the jump to the end. */
  above?: ReactNode;
  ref?: Ref<ComposerHandle>;
}) {
  const { t } = useMessages();
  // The server's render has no storage: what was kept is read once hydrated, and holds until the person types.
  const before = useSyncExternalStore(neverChanges, () => (kept ? unsent(kept) : ""), () => "");
  const [typed, setText] = useState<string | null>(initial || null);
  // Another box's key (the organisation changed under the page): what was typed stays with the former one.
  const [keptAs, setKeptAs] = useState(kept);
  if (keptAs !== kept) {
    setKeptAs(kept);
    if (keptAs !== undefined) setText(null);
  }
  const text = typed ?? before;
  useEffect(() => {
    if (kept && typed !== null) keepUnsent(kept, typed);
  }, [kept, typed]);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = field.current;
    if (!focusOnMount || !el) return;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
  }, [focusOnMount]);

  // Grow to the text: measure from "auto" so the box also shrinks when text is removed.
  useLayoutEffect(() => {
    const el = field.current;
    if (!el) return;
    const max = composerMaxPx();
    el.style.height = "auto";
    const wanted = el.scrollHeight;
    if (wanted > 0) el.style.height = `${Math.min(wanted, max)}px`;
    el.style.overflowY = wanted > max ? "auto" : "hidden";
  }, [text]);

  // A text written for the person (a suggestion, `replaceRange`) puts the cursor where it says, once drawn.
  const caretTo = useRef<number | null>(null);
  const [caretAt, setCaret] = useState<number | null>(null);
  const caret = Math.min(caretAt ?? text.length, text.length);
  useLayoutEffect(() => {
    const el = field.current;
    const at = caretTo.current;
    if (!el || at === null) return;
    caretTo.current = null;
    el.setSelectionRange(at, at);
    if (at === el.value.length) el.scrollTop = el.scrollHeight;
  }, [text]);

  function write(value: string, at: number) {
    const el = field.current;
    el?.focus();
    setCaret(at);
    if (el?.value === value) el.setSelectionRange(at, at);
    else {
      caretTo.current = at;
      setText(value);
    }
  }

  const replaceRange = (start: number, end: number, insert: string) => write(text.slice(0, start) + insert + text.slice(end), start + insert.length);

  // The suggestion the box holds untouched: the next one takes its place.
  const suggested = useRef<string | null>(null);

  const assisting = useRef<ComposerAssistHandle>(null);
  const mentions = useMentions(kept, initialMentions);
  const [list, setList] = useState<ComposerList | null>(null);
  const [focused, setFocused] = useState(false);

  const thread = files && "conversation" in files ? files : null;
  const pending = files && "pending" in files ? files.pending : null;
  const attached = useComposerFiles(thread?.conversation ?? null, thread?.ticket ?? null);
  const source: FileSource = pending ?? attached;
  const ticket = thread?.ticket ?? null;

  function submit() {
    const value = text.trim();
    if (!value || locked || attached.waiting) return;
    // The one place that decides what Enter does while an answer is being written: today, nothing.
    if (busy) return;
    if (!keepWhileSending) setText("");
    const given = attached.chips.filter((c) => c.state === "ready");
    const named = mentions.of(value);
    const also = named.length > 0 ? { mentions: named } : {};
    const outcome = thread
      ? onSend(value, { files: attached.readyIds, images: attached.readyImageIds, ...also })
      : named.length > 0
        ? onSend(value, { files: [], images: [], ...also })
        : onSend(value);
    if (thread) void attached.sent();
    if (!outcome || typeof outcome !== "object") return;
    if (keepWhileSending) {
      void outcome.then(
        (ok) => {
          // Gone: unless the person wrote something else meanwhile, the box and what it kept are emptied.
          const now = field.current?.value;
          if (ok === false || (now !== undefined && now.trim() !== value)) return;
          if (kept) keepUnsent(kept, "");
          setText("");
        },
        () => undefined,
      );
      return;
    }
    // A send that fails (false, or a rejection) gives the question back with its files: nobody retypes a long one.
    const restore = () => {
      setText((now) => (now ?? before) || value);
      if (given.length > 0) attached.restore(given);
    };
    void outcome.then((ok) => (ok === false ? restore() : undefined), restore);
  }

  function dropped(list: FileList | File[] | null) {
    if (files && !locked && list && list.length > 0) source.add(Array.from(list));
  }

  useImperativeHandle(ref, () => ({
    addFiles: (given) => dropped(given),
    focus: () => field.current?.focus(),
    giveBack: (value, named) => {
      named?.forEach(mentions.keep);
      setText((now) => (now ?? before) || value);
    },
    draft: (value) => {
      if (text.trim()) return false;
      setText(value);
      field.current?.focus();
      return true;
    },
    suggest: (value) => {
      const replaces = !text.trim() || text === suggested.current;
      const next = replaces ? value : `${text.trimEnd()}\n${value}`;
      suggested.current = replaces ? value : null;
      write(next, next.length);
    },
    mention: () => {
      if (Assist) replaceRange(caret, caret, /(^|\s)$/.test(text.slice(0, caret)) ? "@" : " @");
    },
  }));

  const empty = !text.trim();
  const send = attached.waiting ? t("ask.fileWait") : (sendLabel ?? (research?.on ? t("ask.research.send") : t("ask.send")));
  const testid = variant === "start" ? "start" : "composer";
  const start = variant === "start";
  // The start box is the page's own gesture: its paperclip and Send are 44 px under a finger.
  const target = start ? "pointer-coarse:size-11" : "pointer-coarse:size-10";
  return (
    // Dropping is a pointer shortcut; the paperclip is the keyboard path.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <form
      className={cn(sticky ? "sticky bottom-0 z-10 space-y-2 bg-gradient-to-t from-surface from-70% to-transparent pt-6 pb-3" : "space-y-2")}
      data-testid={start ? "start-composer" : "composer"}
      aria-busy={locked || undefined}
      // A press in the box, its field and its buttons alike, keeps an open side panel (an artifact's preview): the
      // person writes with the preview in view, and a page running in it stays under its keyboard protection
      // (ADR 0293 §10, ADR 0301; e2e-pages/hostile-page.spec.ts). A press anywhere else still closes it.
      {...keepsSidePanel}
      onDragOver={
        files
          ? (event) => {
              if (!carriesFiles(event.dataTransfer)) return;
              event.preventDefault();
              setDragging(true);
            }
          : undefined
      }
      onDragLeave={files ? () => setDragging(false) : undefined}
      onDrop={
        files
          ? (event) => {
              setDragging(false);
              if (!carriesFiles(event.dataTransfer)) return;
              event.preventDefault();
              dropped(event.dataTransfer.files);
            }
          : undefined
      }
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      // Only the text sends: Enter in another field of the box (a control in `tools`, "Also add to the ticket")
      // would otherwise submit the form, and with it a message still being written (implicit submission).
      onKeyDown={(event) => {
        if (event.key === "Enter" && event.target instanceof HTMLInputElement) event.preventDefault();
      }}
    >
      {above}
      <div className="relative">
      {glow && (
        <span
          aria-hidden
          data-testid="start-glow"
          className="pointer-events-none absolute -inset-1.5 rounded-panel border border-primary-line bg-primary-subtle opacity-70 blur-[2px] motion-safe:animate-pulse motion-safe:[animation-duration:5s]"
        />
      )}
      {Assist && (
        <Assist
          ref={assisting}
          text={text}
          caret={caret}
          replaceRange={replaceRange}
          addMention={(mention) => mentions.add(mention, text)}
          research={research}
          focused={focused}
          named={mentions.of(text)}
          describe={setList}
        />
      )}
      <div
        className={cn(
          "relative rounded-panel border bg-raised transition-colors duration-150",
          start ? "shadow-sm" : "shadow-raised",
          dragging ? "border-dashed border-primary bg-primary-subtle" : "border-line-strong focus-within:border-ink-subtle",
        )}
      >
        {files && <FileChips chips={source.chips} onRemove={(chip) => source.remove(chip)} testid={testid} disabled={locked} />}
        <Textarea
          aria-label={t("ask.composerLabel")}
          // A combobox while a list is open (ADR 0361): a plain message field the rest of the time.
          {...(Assist && { "aria-autocomplete": "list" as const })}
          {...(list && { role: "combobox", "aria-expanded": true, "aria-controls": list.id, "aria-activedescendant": list.active })}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          aria-describedby={hint ? hintId : undefined}
          placeholder={research?.on ? t("ask.research.placeholder") : (placeholder ?? t("ask.placeholder"))}
          value={text}
          ref={field}
          rows={start ? 2 : 1}
          // The console's field, made borderless inside the box: the box carries the border and the focus.
          className={cn(
            "block resize-none rounded-none border-0 bg-transparent px-4 text-[15px] leading-6 placeholder:text-ink-placeholder hover:border-0 focus:border-0",
            start ? "min-h-16 pt-3 pb-1 pointer-coarse:min-h-16" : "min-h-0 pt-3.5 pb-1.5 pointer-coarse:min-h-0",
          )}
          onChange={(event) => {
            setText(event.target.value);
            setCaret(event.target.selectionStart);
          }}
          onSelect={(event) => setCaret(event.currentTarget.selectionStart)}
          onPaste={
            files
              ? (event) => {
                  if (event.clipboardData.files.length > 0 && !event.clipboardData.getData("text/plain")) {
                    event.preventDefault();
                    dropped(event.clipboardData.files);
                  }
                }
              : undefined
          }
          onKeyDown={(event) => {
            if (!event.nativeEvent.isComposing && assisting.current?.onKeyDown(event)) {
              event.preventDefault();
              return;
            }
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              submit();
            }
          }}
        />
        {hint && (
          <span id={hintId} className="sr-only">
            {t("ask.hint")}
            {files ? ` ${t("ask.attachHint")}` : ""}
          </span>
        )}
        {/* The controls wrap to a second line when the row is full (a 360 px phone, in French, with the Research
            switch, the effort and the model): the Send button keeps its place and its size at the end (S63-92). */}
        <div className="flex items-end gap-1 px-2 pb-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1" data-testid="composer-tools">
            {files && (
              <>
                <input
                  ref={picker}
                  type="file"
                  multiple
                  hidden
                  accept={DISCUSSION_ACCEPT}
                  data-testid={`${testid}-file-input`}
                  onChange={(event) => {
                    const chosen = event.target.files;
                    dropped(chosen);
                    event.target.value = "";
                  }}
                />
                <Tip label={t("ask.attachHint")} align="start">
                  <button
                    type="button"
                    aria-label={t("ask.attach")}
                    disabled={locked}
                    onClick={() => picker.current?.click()}
                    className={cn("inline-flex size-8 items-center justify-center rounded text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:opacity-40", target)}
                  >
                    <Paperclip size={17} aria-hidden />
                  </button>
                </Tip>
              </>
            )}
            {research && (
              <button
                type="button"
                role="switch"
                aria-checked={research.on}
                disabled={locked}
                title={t("ask.research.switchHint")}
                onClick={() => research.onChange(!research.on)}
                data-testid="research-switch"
                className={cn(
                  "h-8 rounded border px-3 text-xs font-medium transition-colors disabled:opacity-40 pointer-coarse:h-10",
                  research.on ? "border-primary-line bg-primary-subtle text-primary-text" : "border-transparent text-ink-muted hover:bg-surface-muted hover:text-ink",
                )}
              >
                {t("ask.research.switch")}
              </button>
            )}
            {tools}
            {dragging && files && (
              <span className="truncate px-1 text-xs text-primary-text" role="status">
                {t("ask.dropHere")}
              </span>
            )}
          </div>
          {onCancel && !busy && (
            <button
              type="button"
              onClick={onCancel}
              className="h-8 rounded px-3 text-xs font-medium text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:h-10"
            >
              {t("ask.editCancel")}
            </button>
          )}
          {busy ? (
            <Tip label={t("ask.stop")} align="end">
              <button
                type="button"
                aria-label={t("ask.stop")}
                onClick={onStop}
                className="inline-flex size-8 items-center justify-center rounded bg-inverse text-inverse-ink transition-colors hover:bg-inverse-hover pointer-coarse:size-10"
              >
                <Square size={12} fill="currentColor" aria-hidden />
              </button>
            </Tip>
          ) : (
            <Tip label={hint ? `${send} · ${t("ask.hint")}` : send} align="end">
              <button
                type="submit"
                aria-label={send}
                disabled={empty || locked || attached.waiting}
                className={cn(
                  "inline-flex size-8 items-center justify-center rounded transition-colors",
                  target,
                  "bg-inverse text-inverse-ink hover:bg-inverse-hover",
                  "disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-ink-subtle",
                )}
              >
                {attached.waiting ? <Loader2 size={15} className="motion-safe:animate-spin" aria-hidden /> : <ArrowUp size={17} aria-hidden />}
              </button>
            </Tip>
          )}
        </div>
      </div>
      </div>
      {source.notes.map((note) => (
        <p key={note} className="px-3 text-xs text-danger-text" role="alert">
          {note}
        </p>
      ))}
      {ticket && attached.chips.length > 0 && (
        <label className="flex items-start gap-2 px-3 text-xs">
          <input type="checkbox" checked={attached.alsoAdd} onChange={(event) => attached.setAlsoAdd(event.target.checked)} />
          <span>
            {t("ask.alsoAdd", { ticket: ticket.label })}
            <span className="block text-ink-muted">{t("ask.alsoAddNote")}</span>
          </span>
        </label>
      )}
    </form>
  );
}
