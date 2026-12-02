// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Button, Textarea } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** The tallest the box grows before it scrolls inside, in pixels. */
export const COMPOSER_MAX_PX = 240;

/**
 * The box a person writes in. Enter sends, Shift+Enter starts a new line (and Enter while an input method is
 * composing, or on an empty box, does nothing). The box grows with what is written, up to `COMPOSER_MAX_PX`,
 * and `sticky` keeps it at the bottom of the scrolling area. While a turn runs the box stays editable but Send
 * becomes Stop.
 */
export function Composer({
  onSend,
  onStop,
  busy = false,
  initial = "",
  focusOnMount = false,
  sendLabel,
  onCancel,
  hint = true,
  sticky = false,
  research,
}: {
  onSend: (text: string) => void;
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
}) {
  const { t } = useMessages();
  const [text, setText] = useState(initial);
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

  function submit() {
    const value = text.trim();
    if (!value || busy) return;
    setText("");
    onSend(value);
  }

  return (
    <form
      className={sticky ? "sticky bottom-0 space-y-2 bg-surface pb-2 pt-2" : "space-y-2"}
      data-testid="composer"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Textarea
        aria-label={t("ask.composerLabel")}
        aria-describedby={hint ? hintId : undefined}
        placeholder={research?.on ? t("ask.research.placeholder") : t("ask.placeholder")}
        value={text}
        ref={field}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit();
          }
        }}
      />
      {hint && (
        <p id={hintId} className="text-xs text-ink-muted">
          {t("ask.hint")}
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
        {busy ? (
          <Button tone="default" onClick={onStop}>
            {t("ask.stop")}
          </Button>
        ) : (
          <Button type="submit" tone="primary" disabled={!text.trim()}>
            {sendLabel ?? (research?.on ? t("ask.research.send") : t("ask.send"))}
          </Button>
        )}
        {onCancel && !busy && (
          <Button onClick={onCancel}>{t("ask.editCancel")}</Button>
        )}
      </div>
    </form>
  );
}
