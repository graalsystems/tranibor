// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  Check,
  Copy,
  Pencil,
  RotateCcw,
  ThumbsDown,
  ThumbsUp,
  X,
} from "lucide-react";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Button, ErrorNote, Textarea } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { Tip } from "./tip";

/** The look of a small ghost icon button under a message, for a trigger that cannot be an `IconAction` (a popover's). */
export const ICON_ACTION = cn(
  "inline-flex size-7 items-center justify-center rounded text-ink-muted transition-colors duration-150",
  "hover:bg-surface-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-focus pointer-coarse:size-10",
  "aria-expanded:bg-surface-muted aria-expanded:text-ink",
);

/**
 * Where a row's tooltips sit against their buttons: centred, or, in a row at the end of the column (the person's
 * bubble), ending with their button, so the tip of the row's last button never runs past the screen's edge (a
 * centred "Modifier" ran 6 px past a 390 px screen and let the page scroll sideways, S63-91b).
 */
export const TipAlign = createContext<"center" | "end">("center");

/** A small ghost icon button with a tooltip: the one shape of every action under a message (S63-91). */
export function IconAction({
  label,
  onClick,
  pressed,
  children,
}: {
  label: string;
  onClick: () => void;
  pressed?: boolean;
  children: ReactNode;
}) {
  const align = useContext(TipAlign);
  return (
    <Tip label={label} align={align}>
      <button
        type="button"
        aria-label={label}
        aria-pressed={pressed}
        onClick={onClick}
        className={cn(ICON_ACTION, pressed && "bg-surface-muted text-ink")}
      >
        {children}
      </button>
    </Tip>
  );
}

/** Copies `text` to the clipboard and says for two seconds whether it did: a refused clipboard is never silent. */
export function CopyButton({
  text,
  label,
}: {
  text: string;
  /** A name for this button when several sit on a page (default: "Copy"). */
  label?: string;
}) {
  const { t } = useMessages();
  const [outcome, setOutcome] = useState<"copied" | "failed" | null>(null);
  useEffect(() => {
    if (!outcome) return;
    const timer = setTimeout(() => setOutcome(null), 2000);
    return () => clearTimeout(timer);
  }, [outcome]);
  async function copy() {
    try {
      // Absent over plain HTTP, refused by some browsers' policies: both throw here.
      await navigator.clipboard.writeText(text);
      setOutcome("copied");
    } catch {
      setOutcome("failed");
    }
  }
  return (
    <IconAction
      label={
        outcome === "copied"
          ? t("ask.copied")
          : outcome === "failed"
            ? t("ask.copyFailed")
            : (label ?? t("ask.copy"))
      }
      onClick={() => void copy()}
    >
      {outcome === "copied" ? (
        <Check size={15} aria-hidden />
      ) : outcome === "failed" ? (
        <X size={15} aria-hidden />
      ) : (
        <Copy size={15} aria-hidden />
      )}
    </IconAction>
  );
}

export function RetryButton({ onRetry }: { onRetry: () => void }) {
  const { t } = useMessages();
  return (
    <IconAction label={t("ask.retry")} onClick={onRetry}>
      <RotateCcw size={15} aria-hidden />
    </IconAction>
  );
}

export function EditButton({ onEdit }: { onEdit: () => void }) {
  const { t } = useMessages();
  return (
    <IconAction label={t("ask.edit")} onClick={onEdit}>
      <Pencil size={15} aria-hidden />
    </IconAction>
  );
}

/**
 * The actions under one message, in one row of small icon buttons: copy the message, retry, edit (the person's last
 * message), and a thumb up or down on an answer. The row shows on hover and on keyboard focus; `always` keeps
 * it shown (the last answer, a touch screen, a thumb being commented). Pressing a thumb records it at once, then
 * offers an optional comment under the row, which replaces the same feedback (the API keeps one per answer);
 * once the comment is sent, the row says thank you instead of the thumbs.
 */
export function MessageActions({
  copy,
  onRetry,
  onEdit,
  feedback,
  always = false,
  align = "start",
  more,
}: {
  /** The text Copy puts on the clipboard; absent, no Copy. */
  copy?: string;
  onRetry?: () => void;
  onEdit?: () => void;
  /** The answer's conversation and number (`messages[].response`): present, the row carries the thumbs. */
  feedback?: { conversation: string; response: number | null | undefined };
  always?: boolean;
  align?: "start" | "end";
  /** More actions in the row, after Retry: the answer's details (S63-87). */
  more?: ReactNode;
}) {
  const { t } = useMessages();
  const [rating, setRating] = useState<"up" | "down" | null>(null);
  const [comment, setComment] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (rating) field.current?.focus();
  }, [rating]);
  // The posts go one after the other, so the last press is the one the server keeps.
  const queue = useRef<Promise<void>>(Promise.resolve());
  const latest = useRef(0);
  const stored = useRef<"up" | "down" | null>(null);

  /** Shows `next` as pressed and records it; a failure of the latest post shows what is stored again. */
  function store(next: "up" | "down", text: string | null, done?: () => void) {
    if (!feedback) return;
    const mine = ++latest.current;
    setRating(next);
    setError(null);
    const post = () =>
      assistantsApi.conversationFeedback(feedback.conversation, {
        rating: next,
        comment: text,
        ...(typeof feedback.response === "number"
          ? { response: feedback.response }
          : {}),
      });
    queue.current = queue.current.then(post).then(
      () => {
        stored.current = next;
        if (mine === latest.current) done?.();
      },
      () => {
        if (mine !== latest.current) return;
        setRating(stored.current);
        setError(t("ask.feedbackFailed"));
      },
    );
  }

  /** A press on a thumb; on the one already recorded it posts nothing, so a comment is never erased. */
  function rate(next: "up" | "down") {
    if (next !== rating) store(next, null);
  }

  const shown = always || (rating !== null && !sent);
  return (
    <TipAlign.Provider value={align === "end" ? "end" : "center"}>
      <div
        className={cn(
          "space-y-2",
          align === "end" && "flex flex-col items-end",
        )}
      >
        <div
          data-testid="message-actions"
          data-always={shown ? "" : undefined}
          className={cn(
            "-ml-1.5 flex min-h-7 flex-wrap items-center gap-0.5 transition-opacity duration-150",
            align === "end" && "-mr-1.5 ml-0",
            shown
              ? "opacity-100"
              : "opacity-0 group-hover/msg:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100",
          )}
        >
          {copy !== undefined && <CopyButton text={copy} />}
          {onEdit && <EditButton onEdit={onEdit} />}
          {onRetry && <RetryButton onRetry={onRetry} />}
          {more}
          {feedback &&
            (sent ? (
              <span
                className="ml-1 inline-flex items-center gap-1 text-xs text-ink-muted"
                role="status"
              >
                {rating === "down" ? (
                  <ThumbsDown size={13} aria-hidden />
                ) : (
                  <ThumbsUp size={13} aria-hidden />
                )}
                {t("ask.feedbackThanks")}
              </span>
            ) : (
              <>
                <IconAction
                  label={t("ask.goodAnswer")}
                  pressed={rating === "up"}
                  onClick={() => rate("up")}
                >
                  <ThumbsUp
                    size={15}
                    aria-hidden
                    fill={rating === "up" ? "currentColor" : "none"}
                  />
                </IconAction>
                <IconAction
                  label={t("ask.badAnswer")}
                  pressed={rating === "down"}
                  onClick={() => rate("down")}
                >
                  <ThumbsDown
                    size={15}
                    aria-hidden
                    fill={rating === "down" ? "currentColor" : "none"}
                  />
                </IconAction>
              </>
            ))}
        </div>
        {feedback && rating && !sent && (
          <div className="w-full max-w-md space-y-2">
            <Textarea
              ref={field}
              aria-label={t("ask.feedbackComment")}
              placeholder={t("ask.feedbackPlaceholder")}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className="min-h-16"
            />
            <Button
              size="sm"
              onClick={() =>
                store(rating, comment.trim() || null, () => setSent(true))
              }
            >
              {t("ask.feedbackSend")}
            </Button>
          </div>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </TipAlign.Provider>
  );
}
