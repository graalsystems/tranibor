// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Button, Textarea } from "@/components/ui";
import { DISCUSSION_ACCEPT, type FileChip } from "@/lib/discussion-files";
import { useMessages } from "@/lib/i18n";
import { useComposerFiles, type TicketTarget } from "./use-composer-files";

/** The tallest the box grows before it scrolls inside, in pixels. */
export const COMPOSER_MAX_PX = 240;

function carriesFiles(data: DataTransfer | null): boolean {
  return !!data && Array.from(data.types ?? []).includes("Files");
}

/**
 * The box a person writes in. Enter sends, Shift+Enter starts a new line (and Enter while an input method is
 * composing, or on an empty box, does nothing). The box grows with what is written, up to `COMPOSER_MAX_PX`,
 * and `sticky` keeps it at the bottom of the scrolling area. While a turn runs the box stays editable but Send
 * becomes Stop.
 */
export function Composer({
  onSend,
  files,
  onStop,
  busy = false,
  initial = "",
  focusOnMount = false,
  sendLabel,
  onCancel,
  hint = true,
  sticky = false,
  research,
  placeholder,
}: {
  /** `options.files`: the ids of the discussion's files the message is about (S63-70). */
  onSend: (text: string, options?: { files: string[] }) => void | boolean | Promise<boolean | void>;
  /** Present: the box takes files (drop, paste, a button) for this discussion, and the ticket it may also copy them to. */
  files?: { conversation: string; ticket: TicketTarget | null };
  onStop?: () => void;
  busy?: boolean;
  initial?: string;
  focusOnMount?: boolean;
  sendLabel?: string;
  onCancel?: () => void;
  hint?: boolean;
  sticky?: boolean;
  /** The Research switch (S63-78): when it is on, Send starts a research job with the text instead of a turn. */
  research?: { on: boolean; onChange: (on: boolean) => void };
  /** Replaces the usual placeholder (the home's box says what Ask can be asked). */
  placeholder?: string;
}) {
  const { t } = useMessages();
  const [text, setText] = useState(initial);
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
    el.style.height = "auto";
    const wanted = el.scrollHeight;
    if (wanted > 0) el.style.height = `${Math.min(wanted, COMPOSER_MAX_PX)}px`;
    el.style.overflowY = wanted > COMPOSER_MAX_PX ? "auto" : "hidden";
  }, [text]);

  const attached = useComposerFiles(files?.conversation ?? null, files?.ticket ?? null);
  const ticket = files?.ticket ?? null;

  function submit() {
    const value = text.trim();
    if (!value || busy || attached.waiting) return;
    setText("");
    const outcome = files ? onSend(value, { files: attached.readyIds }) : onSend(value);
    if (files) void attached.sent();
    // A send that fails (false, or a rejection) gives the question back: nobody retypes a long one.
    if (outcome && typeof outcome === "object") {
      const restore = () => setText((now) => (now ? now : value));
      void outcome.then((ok) => (ok === false ? restore() : undefined), restore);
    }
  }

  function dropped(list: FileList | null) {
    if (files && list && list.length > 0) attached.add(Array.from(list));
  }

  return (
    // Dropping is a pointer shortcut; the "Attach files" button is the keyboard path.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <form
      className={`${sticky ? "sticky bottom-0 space-y-2 bg-surface pb-2 pt-2" : "space-y-2"}${dragging ? " rounded-control outline-dashed outline-2 outline-line" : ""}`}
      data-testid="composer"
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
    >
      <Textarea
        aria-label={t("ask.composerLabel")}
        aria-describedby={hint ? hintId : undefined}
        placeholder={research?.on ? t("ask.research.placeholder") : (placeholder ?? t("ask.placeholder"))}
        value={text}
        ref={field}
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
      {dragging && files && (
        <p className="text-xs text-ink" role="status">
          {t("ask.dropHere")}
        </p>
      )}
      {files && <FileChips chips={attached.chips} onRemove={attached.remove} />}
      {attached.notes.map((note) => (
        <p key={note} className="text-xs text-danger" role="alert">
          {note}
        </p>
      ))}
      {files && ticket && attached.chips.length > 0 && (
        <label className="flex items-start gap-2 text-xs">
          <input type="checkbox" checked={attached.alsoAdd} onChange={(event) => attached.setAlsoAdd(event.target.checked)} />
          <span>
            {t("ask.alsoAdd", { ticket: ticket.label })}
            <span className="block text-ink-muted">{t("ask.alsoAddNote")}</span>
          </span>
        </label>
      )}
      {hint && (
        <p id={hintId} className="text-xs text-ink-muted">
          {t("ask.hint")}
          {files ? ` ${t("ask.attachHint")}` : ""}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {research && (
          <button
            type="button"
            role="switch"
            aria-checked={research.on}
            title={t("ask.research.switchHint")}
            onClick={() => research.onChange(!research.on)}
            data-testid="research-switch"
            className={`rounded-md border px-3 py-1 text-xs ${research.on ? "border-accent-line bg-accent-soft font-medium text-accent-strong" : "text-ink-muted"}`}
          >
            {t("ask.research.switch")}
          </button>
        )}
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
            <Button type="button" onClick={() => picker.current?.click()}>
              {t("ask.attach")}
            </Button>
          </>
        )}
        {busy ? (
          <Button tone="default" onClick={onStop}>
            {t("ask.stop")}
          </Button>
        ) : (
          <Button type="submit" tone="primary" disabled={!text.trim() || attached.waiting}>
            {attached.waiting ? t("ask.fileWait") : (sendLabel ?? (research?.on ? t("ask.research.send") : t("ask.send")))}
          </Button>
        )}
        {onCancel && !busy && (
          <Button onClick={onCancel}>{t("ask.editCancel")}</Button>
        )}
      </div>
    </form>
  );
}

const STATE_KEY = {
  uploading: "ask.fileUploading",
  reading: "ask.fileReading",
  ready: "ask.fileReady",
  failed: "ask.fileFailed",
} as const;

/** The files of the message being written, each with where it stands; a failed one says why. */
function FileChips({ chips, onRemove }: { chips: FileChip[]; onRemove: (chip: FileChip) => void }) {
  const { t } = useMessages();
  if (chips.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2" data-testid="composer-files">
      {chips.map((chip) => (
        <li key={chip.key} className="flex flex-wrap items-center gap-2 rounded-control border border-line px-2 py-1 text-xs" data-state={chip.state}>
          <span className="break-all" data-verbatim>
            {chip.file.name}
          </span>
          <span className={chip.state === "failed" ? "text-danger" : "text-ink-muted"}>
            {t(STATE_KEY[chip.state])}
          </span>
          <button type="button" className="underline" aria-label={t("ask.fileRemove", { name: chip.file.name })} onClick={() => onRemove(chip)}>
            ×
          </button>
          {chip.state === "failed" && chip.error && (
            <span role="alert" className="basis-full text-danger" data-testid="composer-file-error">
              {t(chip.error === "upload" ? "ask.fileFailedUpload" : "ask.fileFailedRead")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
