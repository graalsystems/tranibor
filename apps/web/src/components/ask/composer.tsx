// SPDX-License-Identifier: Apache-2.0
"use client";

import { ArrowUp, FileText, Loader2, Paperclip, Square, X } from "lucide-react";
import { useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode, type Ref } from "react";
import { keepsSidePanel } from "@/components/side-panel";
import { Textarea } from "@/components/ui";
import { DISCUSSION_ACCEPT, fileErrorMessage, isImageName, type FileChip } from "@/lib/discussion-files";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { keepUnsent, unsent } from "@/lib/unsent";
import { ImageThumb } from "./discussion-images";
import { Tip } from "./tip";
import { useComposerFiles, type TicketTarget } from "./use-composer-files";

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
  giveBack: (text: string) => void;
  /** Puts a text in an empty box, for the person to send or not (ADR 0353); false when they wrote something. */
  draft: (text: string) => boolean;
}

/**
 * The box a person writes in (S63-91): one rounded box with the text, the attached files as chips, a paperclip,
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
  research,
  placeholder,
  tools,
  above,
  ref,
}: {
  /** `options.files`: the ids of the discussion's files the message is about (S63-70). */
  /**
   * `options.images`: those of the files that are images (S63-93), shown with the message on its way. A promise
   * that resolves to false says the API refused the message before its turn started: the box gets it back.
   */
  onSend: (text: string, options?: { files: string[]; images: string[] }) => void | boolean | Promise<boolean | void>;
  /** Present: the box takes files (drop, paste, a button) for this discussion, and the ticket it may also copy them to. */
  files?: { conversation: string; ticket: TicketTarget | null };
  onStop?: () => void;
  busy?: boolean;
  initial?: string;
  /** Where what is typed and not sent is kept for the tab (`lib/unsent.ts`): the discussion's id. */
  kept?: string;
  focusOnMount?: boolean;
  sendLabel?: string;
  onCancel?: () => void;
  hint?: boolean;
  sticky?: boolean;
  /** The Research switch (S63-78): when it is on, Send starts a research job with the text instead of a turn. */
  research?: { on: boolean; onChange: (on: boolean) => void };
  /** Replaces the usual placeholder (the home's box says what Ask can be asked). */
  placeholder?: string;
  /** Controls set in the box's bottom row, after the paperclip: the effort chip, a model chip. */
  tools?: ReactNode;
  /** Shown just above the box, inside the sticky area: what waits for the person, the jump to the end. */
  above?: ReactNode;
  ref?: Ref<ComposerHandle>;
}) {
  const { t } = useMessages();
  // The server's render has no storage: what was kept is read once hydrated, and holds until the person types.
  const before = useSyncExternalStore(neverChanges, () => (kept ? unsent(kept) : ""), () => "");
  const [typed, setText] = useState<string | null>(initial || null);
  const text = typed ?? before;
  useEffect(() => {
    if (kept && typed !== null) keepUnsent(kept, typed);
  }, [kept, typed]);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focusOnMount) field.current?.focus();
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

  const attached = useComposerFiles(files?.conversation ?? null, files?.ticket ?? null);
  const ticket = files?.ticket ?? null;

  function submit() {
    const value = text.trim();
    if (!value || busy || attached.waiting) return;
    setText("");
    const given = files ? attached.chips.filter((c) => c.state === "ready") : [];
    const outcome = files ? onSend(value, { files: attached.readyIds, images: attached.readyImageIds }) : onSend(value);
    if (files) void attached.sent();
    // A send that fails (false, or a rejection) gives the question back with its files: nobody retypes a long one.
    if (outcome && typeof outcome === "object") {
      const restore = () => {
        setText((now) => (now ?? before) || value);
        if (given.length > 0) attached.restore(given);
      };
      void outcome.then((ok) => (ok === false ? restore() : undefined), restore);
    }
  }

  function dropped(list: FileList | File[] | null) {
    if (files && list && list.length > 0) attached.add(Array.from(list));
  }

  useImperativeHandle(ref, () => ({
    addFiles: (given) => dropped(given),
    focus: () => field.current?.focus(),
    giveBack: (value) => setText((now) => (now ?? before) || value),
    draft: (value) => {
      if (text.trim()) return false;
      setText(value);
      field.current?.focus();
      return true;
    },
  }));

  const empty = !text.trim();
  const send = attached.waiting ? t("ask.fileWait") : (sendLabel ?? (research?.on ? t("ask.research.send") : t("ask.send")));
  return (
    // Dropping is a pointer shortcut; the paperclip is the keyboard path.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <form
      className={cn(sticky ? "sticky bottom-0 z-10 space-y-2 bg-gradient-to-t from-surface from-70% to-transparent pt-6 pb-3" : "space-y-2")}
      data-testid="composer"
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
      <div
        className={cn(
          "rounded-panel border bg-raised shadow-raised transition-colors duration-150",
          dragging ? "border-dashed border-primary bg-primary-subtle" : "border-line-strong focus-within:border-ink-subtle",
        )}
      >
        {files && <FileChips chips={attached.chips} onRemove={attached.remove} />}
        <Textarea
          aria-label={t("ask.composerLabel")}
          aria-describedby={hint ? hintId : undefined}
          placeholder={research?.on ? t("ask.research.placeholder") : (placeholder ?? t("ask.placeholder"))}
          value={text}
          ref={field}
          rows={1}
          // The console's field, made borderless inside the box: the box carries the border and the focus.
          className="block min-h-0 resize-none rounded-none border-0 bg-transparent px-4 pt-3.5 pb-1.5 text-[15px] leading-6 placeholder:text-ink-placeholder hover:border-0 focus:border-0 pointer-coarse:min-h-0"
          onChange={(event) => setText(event.target.value)}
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
                  data-testid="composer-file-input"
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
                    onClick={() => picker.current?.click()}
                    className="inline-flex size-8 items-center justify-center rounded text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink pointer-coarse:size-10"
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
                title={t("ask.research.switchHint")}
                onClick={() => research.onChange(!research.on)}
                data-testid="research-switch"
                className={cn(
                  "h-8 rounded border px-3 text-xs font-medium transition-colors pointer-coarse:h-10",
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
                disabled={empty || attached.waiting}
                className={cn(
                  "inline-flex size-8 items-center justify-center rounded transition-colors pointer-coarse:size-10",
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
      {attached.notes.map((note) => (
        <p key={note} className="px-3 text-xs text-danger-text" role="alert">
          {note}
        </p>
      ))}
      {files && ticket && attached.chips.length > 0 && (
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

const STATE_KEY = {
  uploading: "ask.fileUploading",
  reading: "ask.fileReading",
  ready: "ask.fileReady",
  failed: "ask.fileFailed",
} as const;

/** A file's size in the units a person reads, in their language (`12 kB`, `12 ko`). */
export function sizeOf(bytes: number, locale: string): string {
  const [value, unit] = bytes < 1024 ? [bytes, "byte"] : bytes < 1024 * 1024 ? [bytes / 1024, "kilobyte"] : [bytes / (1024 * 1024), "megabyte"];
  return new Intl.NumberFormat(locale, { style: "unit", unit, unitDisplay: "short", maximumFractionDigits: value < 10 ? 1 : 0 }).format(value);
}

/** The files of the message being written, each a chip with its name, size and where it stands; a failed one says why. */
function FileChips({ chips, onRemove }: { chips: FileChip[]; onRemove: (chip: FileChip) => void }) {
  const { t, locale } = useMessages();
  if (chips.length === 0) return null;
  const failures = chips.filter((chip) => chip.state === "failed" && chip.error);
  return (
    <div className="space-y-1.5 px-3 pt-3">
    <ul className="flex flex-wrap gap-2" data-testid="composer-files">
      {chips.map((chip) => {
        const failed = chip.state === "failed";
        const working = chip.state === "uploading" || chip.state === "reading";
        return (
          <li
            key={chip.key}
            className={cn(
              "flex max-w-full items-center gap-2 rounded-md border py-1.5 pr-1 pl-2 text-xs",
              failed ? "border-failed-line bg-failed-soft" : "border-line bg-surface",
            )}
            data-state={chip.state}
          >
            {isImageName(chip.file.name) && !failed ? (
              <ChipThumb name={chip.file.name} preview={chip.preview ?? null} working={working} />
            ) : (
              <span
                className={cn(
                  "inline-flex size-7 shrink-0 items-center justify-center rounded",
                  failed ? "bg-failed text-surface" : "bg-surface-muted text-ink-muted",
                )}
              >
                {working ? <Loader2 size={14} className="motion-safe:animate-spin" aria-hidden /> : <FileText size={14} aria-hidden />}
              </span>
            )}
            <span className="min-w-0">
              <span className="block max-w-[14rem] truncate font-medium text-ink" data-verbatim title={chip.file.name}>
                {chip.file.name}
              </span>
              <span className={cn("block", failed ? "text-failed-ink" : "text-ink-muted")}>
                <span>{sizeOf(chip.file.size, locale)}</span>
                {" · "}
                <span>{t(STATE_KEY[chip.state])}</span>
              </span>
            </span>
            <button
              type="button"
              className="inline-flex size-6 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink"
              aria-label={t("ask.fileRemove", { name: chip.file.name })}
              onClick={() => onRemove(chip)}
            >
              <X size={13} aria-hidden />
            </button>
          </li>
        );
      })}
    </ul>
      {failures.map((chip) => {
        // An image the API refused says why, in the catalogue's words (S63-93b).
        const why = fileErrorMessage(chip.error ?? "upload");
        return (
          <p key={chip.key} role="alert" className="text-xs text-failed-ink" data-testid="composer-file-error">
            <span data-verbatim>{chip.file.name}</span>
            {": "}
            {t(why.key, why.values)}
          </p>
        );
      })}
    </div>
  );
}

/** An image chip's preview (S63-93): the file the person chose, read locally; a click enlarges it. */
function ChipThumb({ name, preview, working }: { name: string; preview: string | null; working: boolean }) {
  return (
    <span className="relative inline-flex shrink-0" data-testid="composer-image-preview">
      <ImageThumb src={preview} name={name} size={40} />
      {working && (
        <span className="pointer-events-none absolute inset-0 inline-flex items-center justify-center rounded-lg bg-surface/60">
          <Loader2 size={14} className="text-ink motion-safe:animate-spin" aria-hidden />
        </span>
      )}
    </span>
  );
}
