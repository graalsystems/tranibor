// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, Sparkles } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { MarkdownView } from "@/components/markdown-view";
import { Badge, ErrorNote } from "@/components/ui";
import { citationsOf, connectLinksOf, connectLinksOfSteps } from "@/lib/assistants";
import { assistantsApi, type Conversation, type ConversationMessage } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { effortOf } from "@/lib/effort";
import { useMessages } from "@/lib/i18n";
import { carriesFiles, Composer, type ComposerHandle } from "./composer";
import { EffortChip } from "./effort-chip";
import { useFocusTicket } from "./use-focus-ticket";
import { PrepareAnswer } from "./prepare-answer";
import { DecisionInline } from "./decision-inline";
import { MessageImages } from "./discussion-images";
import { ConnectCards, withoutLinks } from "./connect-card";
import { AnswerDetails } from "./answer-details";
import { MessageActions } from "./message-actions";
import { ReachLine, SourceList } from "./source-list";
import { StepList } from "./step-list";
import { useAutoScroll } from "./use-auto-scroll";
import { useFirstMessage } from "./use-first-message";
import { isHeld, useTurn } from "./use-turn";

/** The accounts an answer says it could not use: the steps that failed for it, then any link in its text. */
function answerLinks(message: ConversationMessage) {
  const fromSteps = connectLinksOfSteps(message.steps ?? []);
  return [...fromSteps, ...withoutLinks(connectLinksOf(message.content), fromSteps)];
}

/** A field the person types into: a paste there is theirs, never taken for the discussion. */
function editable(element: Element): boolean {
  return element.closest("input, textarea, select, [contenteditable]:not([contenteditable='false'])") !== null;
}

/**
 * Whether a paste aimed at `target` is meant for the thread `own`: inside it, or outside every thread but inside
 * the landmark that holds it (`aside`, `main`, a dialog). The body and <html> count as the page's <main>.
 */
function aimedAt(own: Element, target: EventTarget | null): boolean {
  const element = target instanceof Element ? target : null;
  if (element && own.contains(element)) return true;
  if (element && editable(element)) return false;
  if (element?.closest('[data-testid="ask-thread"]')) return false;
  const region = own.closest("aside, main, [role=dialog]");
  if (!element || element === document.body || element === document.documentElement) return region?.tagName === "MAIN";
  return (region ?? document.body).contains(element);
}

/** The assistant's small mark beside its answers: who speaks, without a label or a box. */
function Mark({ live = false }: { live?: boolean }) {
  return (
    <span
      aria-hidden
      className={cn(
        "mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-full border border-agent-line bg-agent-soft text-agent-ink",
        live && "motion-safe:animate-pulse",
      )}
    >
      <Sparkles size={14} />
    </span>
  );
}

/** "Thinking…" with three dots that breathe; the words stay for a screen reader and a reduced-motion reader. */
function Typing({ label }: { label: string }) {
  return (
    <p className="flex h-7 items-center gap-2 text-sm text-ink-muted" data-testid="typing">
      <span aria-hidden className="inline-flex items-center gap-1">
        {[0, 150, 300].map((delay) => (
          <span key={delay} className="size-1.5 rounded-full bg-ink-subtle motion-safe:animate-bounce" style={{ animationDelay: `${delay}ms` }} />
        ))}
      </span>
      <span>{label}</span>
    </p>
  );
}

/** One answer: its steps, its text with numbered sources, the sources, its citations and its actions. */
function Answer({
  message,
  index,
  conversation,
  retry,
  prepare,
  last,
}: {
  message: ConversationMessage;
  index: number;
  conversation: string;
  retry?: () => void;
  prepare?: (key: string) => void;
  last: boolean;
}) {
  const { t } = useMessages();
  const sources = message.sources ?? [];
  const citations = citationsOf(message.content);
  const prefix = `m${index}-`;
  return (
    <article className="group/msg flex gap-3 sm:gap-4" data-testid="answer">
      <Mark />
      <div className="min-w-0 flex-1 space-y-3">
        <h3 className="sr-only">{t("ask.assistant")}</h3>
        <StepList steps={message.steps ?? []} settled />
        <MarkdownView prose text={message.content} sources={sources} idPrefix={prefix} sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
        <SourceList sources={sources} idPrefix={prefix} />
        <ReachLine reach={message.reach} />
        {(message.decisions ?? []).map((d) => (
          <DecisionInline key={d.request} itemId={d.work_item} requestId={d.request} onPrepare={prepare} />
        ))}
        {citations.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label={t("ask.citations")}>
            {citations.map((c) => (
              <li key={`${c.title}@${c.version}`}>
                <Badge tone="info">
                  {c.title} · v{c.version}
                </Badge>
              </li>
            ))}
          </ul>
        )}
        <ConnectCards links={answerLinks(message)} />
        <MessageActions
          copy={message.content}
          onRetry={retry}
          more={<AnswerDetails usage={message.usage} />}
          feedback={{ conversation, response: message.response }}
          always={last}
        />
      </div>
    </article>
  );
}

/** The first line of the note the API adds to a message that attaches files (`ATTACHMENT_NOTE_OPENING`). */
const ATTACHMENT_NOTE = "\n\n[Files attached to this message.";

/** What the person wrote, without the note the API added for the model about the files it attaches. */
export function spoken(content: string): string {
  const at = content.indexOf(ATTACHMENT_NOTE);
  return at < 0 ? content : content.slice(0, at);
}

/**
 * What the person said: a soft bubble on the right, the images it attaches above it (S63-93), with Edit and Try
 * again under the last one.
 */
function Question({
  content,
  conversation,
  images = [],
  onEdit,
  onRetry,
}: {
  content: string;
  conversation: string;
  images?: readonly string[];
  onEdit?: () => void;
  onRetry?: () => void;
}) {
  const { t } = useMessages();
  return (
    <div className="group/msg flex flex-col items-end gap-1" data-testid="question">
      <h3 className="sr-only">{t("ask.you")}</h3>
      <MessageImages conversation={conversation} ids={images} />
      <div className="max-w-[85%] rounded-[1.125rem] bg-surface-muted px-4 py-2.5 text-[15px] leading-6 break-words whitespace-pre-wrap text-ink sm:max-w-[80%]">
        {spoken(content)}
      </div>
      {(onEdit || onRetry) && <MessageActions onEdit={onEdit} onRetry={onRetry} align="end" />}
    </div>
  );
}

/**
 * The discussion (S63-91): a reading column of about 48rem, the person's turns as soft bubbles on the right, the
 * assistant's as plain prose beside a small mark, one row of small actions under each (copy, retry, edit the
 * last question, a thumb), the answer as it streams with what the assistant is doing, numbered sources, and one
 * box at the bottom. What waits for the person's decision is one folded bar above the box. A file dropped or
 * pasted anywhere on the thread goes to the box (a paste outside it only within its own landmark, see `aimedAt`). A turn that another tab or replica runs is followed, or read
 * again every 2 s while the conversation says it is held. `after` is shown at the end of the thread, above the
 * box: the changes the assistant proposes, what it proposes to remember.
 */
export function AskThread({
  id,
  conversation,
  detach = false,
  after,
}: {
  id: string;
  conversation: Conversation | undefined;
  /** The turn survives the client (the side panel closes, the person navigates): ADR 0154 §4. */
  detach?: boolean;
  after?: ReactNode;
}) {
  const { t } = useMessages();
  const turn = useTurn(id, { detach });
  const client = useQueryClient();
  const ticket = useFocusTicket(conversation);
  const composer = useRef<ComposerHandle>(null);
  const [editing, setEditing] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [effortError, setEffortError] = useState<string | null>(null);
  // The choice is kept on the conversation (ADR 0255): every turn after reads it, from any tab.
  async function chooseEffort(effort: ReturnType<typeof effortOf>) {
    setEffortError(null);
    try {
      await assistantsApi.updateConversation(id, { effort });
      await client.invalidateQueries({ queryKey: ["conversation", id] });
    } catch (cause) {
      setEffortError(cause instanceof Error ? cause.message : t("ask.turnFailed"));
    }
  }
  const messages = conversation?.messages ?? [];
  const lastUser = messages.map((m) => m.role).lastIndexOf("user");
  const lastAnswer = messages.map((m) => m.role).lastIndexOf("assistant");
  const shown = turn.replacing && lastUser >= 0 ? messages.slice(0, lastUser) : messages;
  const idle = !turn.busy && !turn.following;

  // A turn this page did not start: follow it once per hold.
  const followed = useRef<string | null>(null);
  const lease = conversation?.turn_lease_until ?? null;
  useEffect(() => {
    if (!lease || !isHeld(conversation) || !idle || followed.current === lease) return;
    followed.current = lease;
    void turn.follow();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lease, idle]);

  // The end of the thread stays in view while it grows, unless the person scrolled up to read.
  // On the page, the end is the bottom of this thread (its box last), not the page's footer below it.
  const end = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const { follow: pin, away, toEnd } = useAutoScroll(
    end,
    `${shown.length}|${turn.pending ?? ""}|${turn.text.length}|${turn.steps.map((s) => s.state).join()}|${turn.sources.length}`,
    root,
  );

  // The first message written on the Ask home (S63-90), handed over in memory: sent once, as if typed here.
  useFirstMessage(id, idle && !!conversation, (first) => {
    pin();
    // A message the API refuses before its turn (a model that does not read the images, S63-93) goes back
    // to the box, as a typed one does: the home it was written on is gone.
    const options = first.files.length ? { files: first.files, images: first.images ?? [] } : undefined;
    void turn.send(first.text, options).then((started) => {
      if (started === false) composer.current?.giveBack(first.text);
    });
  });

  function prepare(key: string) {
    pin();
    void turn.send(`Prepare my answer for ${key}`);
  }

  function retry(text: string) {
    pin();
    setEditing(false);
    void turn.send(text, { replaceLast: true });
  }

  // Files dropped or pasted anywhere on the thread go to the box; the box handles its own (and says so).
  function onDragOver(event: DragEvent<HTMLDivElement>) {
    if (!carriesFiles(event.dataTransfer)) return;
    event.preventDefault();
    setDragging(true);
  }
  function onDrop(event: DragEvent<HTMLDivElement>) {
    setDragging(false);
    if (event.defaultPrevented || !carriesFiles(event.dataTransfer)) return;
    event.preventDefault();
    composer.current?.addFiles(Array.from(event.dataTransfer.files));
  }
  // A paste goes to the focused element, and a click on an answer's text leaves the focus outside the thread
  // (on the page's <main>, or the body): a listener on the thread would never hear it. So the thread listens on
  // the document while it is shown, but takes only a paste aimed at its own region of the page: the thread
  // itself, or, outside every thread, the landmark that holds it (the side panel's <aside>, the page's <main>,
  // a dialog). The side panel stays open over every other page, and a file pasted on that page is not the
  // panel's discussion's. A paste on the body (or <html>) counts as the page's <main>. The box handles its own
  // paste first (and cancels it); a paste into another field of the page (a search, a dialog) stays there; a
  // paste that carries text is left to the browser. The first thread that takes a paste cancels it, so a
  // second thread mounted on the same page never takes it too.
  useEffect(() => {
    function onPaste(event: ClipboardEvent) {
      const data = event.clipboardData;
      const own = root.current;
      if (!own || event.defaultPrevented || !data || data.files.length === 0 || data.getData("text/plain")) return;
      if (!aimedAt(own, event.target)) return;
      event.preventDefault();
      composer.current?.addFiles(Array.from(data.files));
    }
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, []);

  return (
    // Dropping and pasting files on the thread are shortcuts; the paperclip is the keyboard path.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div
      className={cn("relative mx-auto flex w-full max-w-3xl flex-1 flex-col", dragging && "rounded-md outline-2 outline-offset-4 outline-accent outline-dashed")}
      data-testid="ask-thread"
      onDragOver={onDragOver}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={onDrop}
      ref={root}
    >
      <div className="space-y-6 pb-6" aria-live="polite">
        {shown.map((m, index) => {
          const isLastUser = index === lastUser;
          const lastExchangeEnds = isLastUser && lastAnswer < lastUser;
          if (m.role === "user") {
            if (editing && isLastUser)
              return (
                <Composer
                  key={index}
                  initial={m.content}
                  focusOnMount
                  hint={false}
                  sendLabel={t("ask.editSend")}
                  onCancel={() => setEditing(false)}
                  onSend={retry}
                />
              );
            return (
              <Question
                key={index}
                content={m.content}
                conversation={id}
                images={m.images}
                onEdit={isLastUser && idle ? () => setEditing(true) : undefined}
                onRetry={isLastUser && idle && lastExchangeEnds ? () => retry(m.content) : undefined}
              />
            );
          }
          return (
            <Answer
              key={index}
              message={m}
              index={index}
              conversation={id}
              last={index === lastAnswer && idle}
              prepare={idle ? prepare : undefined}
              retry={index === lastAnswer && lastUser === lastAnswer - 1 && idle ? () => retry(messages[lastUser]!.content) : undefined}
            />
          );
        })}
        {turn.pending && <Question content={turn.pending} conversation={id} images={turn.pendingImages} />}
        {(turn.busy || turn.following) && (
          <article className="flex gap-3 sm:gap-4" data-testid="answer-live">
            <Mark live={!turn.text} />
            <div className="min-w-0 flex-1 space-y-3">
              <h3 className="sr-only">{t("ask.assistant")}</h3>
              <StepList steps={turn.steps} />
              <ConnectCards links={connectLinksOfSteps(turn.steps)} />
              {turn.text ? (
                <MarkdownView prose text={turn.text} sources={turn.sources} idPrefix="live-" sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
              ) : (
                <Typing label={turn.following ? t("ask.following") : t("ask.thinking")} />
              )}
              <SourceList sources={turn.sources} idPrefix="live-" />
              <ReachLine reach={turn.reach} />
            </div>
          </article>
        )}
      </div>
      {after}
      <ConnectCards
        links={withoutLinks(turn.missing, lastAnswer >= 0 && !turn.replacing ? answerLinks(messages[lastAnswer]!) : [])}
      />
      {turn.error && <ErrorNote>{turn.error}</ErrorNote>}
      <div ref={end} />
      {/* The thread fills the height it is given (the page under the top bar, the side panel): a short discussion
          leaves this space empty, so the box rests at the bottom as it does once the discussion is long. */}
      <div aria-hidden className="flex-1" />
      <Composer
        sticky
        ref={composer}
        files={{ conversation: id, ticket }}
        busy={turn.busy || turn.following}
        onStop={() => void turn.stop()}
        onSend={(text, options) => {
          pin();
          return turn.send(text, options?.files.length ? options : undefined);
        }}
        tools={<EffortChip value={effortOf(conversation?.effort)} disabled={!idle} onChange={(effort) => void chooseEffort(effort)} />}
        above={
          <>
            {away && (
              <div className="pointer-events-none relative h-0">
                <button
                  type="button"
                  aria-label={t("ask.scrollToEnd")}
                  title={t("ask.scrollToEnd")}
                  onClick={toEnd}
                  className="pointer-events-auto absolute -top-14 left-1/2 inline-flex size-9 -translate-x-1/2 items-center justify-center rounded-full border border-line-strong bg-raised text-ink shadow-raised hover:bg-surface-muted"
                >
                  <ArrowDown size={16} aria-hidden />
                </button>
              </div>
            )}
            {idle && <PrepareAnswer onPrepare={prepare} />}
            {effortError && (
              <p className="px-3 text-xs text-danger" role="alert">
                {effortError}
              </p>
            )}
          </>
        }
      />
    </div>
  );
}
