// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Button, Textarea } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/**
 * The box a person writes in. Enter sends, Shift+Enter starts a new line (and Enter while an input method is
 * composing, or on an empty box, does nothing). While a turn runs the box stays editable but Send becomes Stop.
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
}: {
  onSend: (text: string) => void;
  onStop?: () => void;
  busy?: boolean;
  initial?: string;
  focusOnMount?: boolean;
  sendLabel?: string;
  onCancel?: () => void;
  hint?: boolean;
}) {
  const { t } = useMessages();
  const [text, setText] = useState(initial);
  const hintId = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focusOnMount) field.current?.focus();
  }, [focusOnMount]);

  function submit() {
    const value = text.trim();
    if (!value || busy) return;
    setText("");
    onSend(value);
  }

  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Textarea
        aria-label={t("ask.composerLabel")}
        aria-describedby={hint ? hintId : undefined}
        placeholder={t("ask.placeholder")}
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
      <div className="flex gap-2">
        {busy ? (
          <Button tone="default" onClick={onStop}>
            {t("ask.stop")}
          </Button>
        ) : (
          <Button type="submit" tone="primary" disabled={!text.trim()}>
            {sendLabel ?? t("ask.send")}
          </Button>
        )}
        {onCancel && !busy && (
          <Button onClick={onCancel}>{t("ask.editCancel")}</Button>
        )}
      </div>
    </form>
  );
}
