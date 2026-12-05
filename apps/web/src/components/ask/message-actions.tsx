// SPDX-License-Identifier: Apache-2.0
"use client";

import { Check, Copy, Pencil, RotateCcw, ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, ErrorNote, Textarea, buttonClasses } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** Copies `text` to the clipboard and says so for two seconds. */
export function CopyButton({ text }: { text: string }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);
  return (
    <Button
      size="sm"
      aria-label={copied ? t("ask.copied") : t("ask.copy")}
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => setCopied(true));
      }}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
    </Button>
  );
}

export function RetryButton({ onRetry }: { onRetry: () => void }) {
  const { t } = useMessages();
  return (
    <Button size="sm" aria-label={t("ask.retry")} onClick={onRetry}>
      <RotateCcw size={14} />
    </Button>
  );
}

export function EditButton({ onEdit }: { onEdit: () => void }) {
  const { t } = useMessages();
  return (
    <Button size="sm" aria-label={t("ask.edit")} onClick={onEdit}>
      <Pencil size={14} />
    </Button>
  );
}

/** A thumb on one answer, with an optional comment. `response` is the answer's number (`messages[].response`). */
export function Feedback({ conversation, response }: { conversation: string; response: number | null | undefined }) {
  const { t } = useMessages();
  const [rating, setRating] = useState<"up" | "down" | null>(null);
  const [comment, setComment] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function send() {
    if (!rating) return;
    setError(null);
    try {
      await assistantsApi.conversationFeedback(conversation, {
        rating,
        comment: comment.trim() || null,
        ...(typeof response === "number" ? { response } : {}),
      });
      setSent(true);
    } catch {
      setError(t("ask.feedbackFailed"));
    }
  }
  if (sent) return <p className="text-xs text-ink-muted">{t("ask.feedbackThanks")}</p>;
  const thumb = (which: "up" | "down", label: string, icon: React.ReactNode) => (
    <button
      type="button"
      aria-label={label}
      aria-pressed={rating === which}
      onClick={() => setRating(which)}
      className={buttonClasses(rating === which ? "primary" : "secondary", "sm")}
    >
      {icon}
    </button>
  );
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1">
        {thumb("up", t("ask.goodAnswer"), <ThumbsUp size={14} />)}
        {thumb("down", t("ask.badAnswer"), <ThumbsDown size={14} />)}
      </div>
      {rating && (
        <div className="space-y-2">
          <Textarea aria-label={t("ask.feedbackComment")} placeholder={t("ask.feedbackPlaceholder")} value={comment} onChange={(e) => setComment(e.target.value)} />
          <Button size="sm" onClick={() => void send()}>
            {t("ask.feedbackSend")}
          </Button>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
