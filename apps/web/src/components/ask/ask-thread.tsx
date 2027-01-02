// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, Sparkles } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { MarkdownView } from "@/components/markdown-view";
import { Badge, Button, ErrorNote } from "@/components/ui";
import { citationsOf, connectLinksOf, connectLinksOfSteps } from "@/lib/assistants";
import { assistantsApi, type Conversation, type ConversationMessage, type MessageArtifact } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { effortOf } from "@/lib/effort";
import { clockOrDate, fullDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { hasReport, isResearchProposal } from "@/lib/research";
import { sayPhrase } from "./phrase";
import { carriesFiles, Composer, type ComposerHandle } from "./composer";
import { ComposerAssist, MentionAbout, MentionOrg } from "./assist/composer-assist";
import { Mentioned } from "./assist/mentioned";
import { mentionsIn, type Mention, MENTIONS_MAX } from "@/lib/mentions";
import { isModelRefusal, ModeChip, useConversationModels, type Choice } from "./mode-chip";
import { SuggestionChips, useDiscussionSuggestions } from "./suggestions";
import { focusOfConversation } from "@/lib/ask-focus";
import { useFocusTicket } from "./use-focus-ticket";
import { PrepareAnswer } from "./prepare-answer";
import { DecisionInline } from "./decision-inline";
import { MessageImages } from "./discussion-images";
import { ConnectCards, withoutLinks } from "./connect-card";
import { ArtifactCards } from "./artifact-cards";
import { InterfaceCards } from "./interface-card";
import { AnswerDetails } from "./answer-details";
import { BudgetLine, budgetRefusalKey } from "./budget-line";
import { MessageActions } from "./message-actions";
import { NextGestures } from "./next-gestures";
import { ResearchCards, ReportSummary, SuggestedResearch, jobsKey } from "./research-card";
import { ReachLine, SourceList } from "./source-list";
import { LongAnswer, StepList } from "./step-list";
import { useAutoScroll } from "./use-auto-scroll";
import { useFirstMessage } from "./use-first-message";
import { useLateDetails } from "./use-late-details";
import { UsageCard, UsageNotice } from "./usage-card";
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
        "mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-pill border border-agent-line bg-agent-soft text-agent-ink",
        live && "motion-safe:animate-pulse",
      )}
    >
      <Sparkles size={14} />
    </span>
  );
}

/** When a message was written, discreetly: the time today, the date otherwise; the full date-time on hover. Nothing when unknown or live. */
function Stamp({ at }: { at?: string | null }) {
  if (!at) return null;
  return (
    <time dateTime={at} title={fullDate(at)} className="text-xs text-ink-muted tabular-nums">
      {clockOrDate(at)}
    </time>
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

/**
 * For each message index, the requests whose decision bar it shows. A request that waits can be named by several
 * answers; one bar per request, under the latest of them, so two bars never act on the same request.
 */
export function latestDecisions(messages: readonly ConversationMessage[]): Map<number, Set<string>> {
  const latest = new Map<string, number>();
  messages.forEach((m, index) => (m.decisions ?? []).forEach((d) => latest.set(d.request, index)));
  const shown = new Map<number, Set<string>>();
  for (const [request, index] of latest) shown.set(index, (shown.get(index) ?? new Set<string>()).add(request));
  return shown;
}

const NO_DECISIONS: ReadonlySet<string> = new Set();

/** The phrase of the note a stopped turn leaves (`conversation_phrases.NOTE_STOPPED`). */
const STOPPED = "note.stopped";

/** One answer: its steps, its text with numbered sources, the sources, its citations and its actions. */
function Answer({
  message,
  index,
  conversation,
  retry,
  prepare,
  last,
  decisions,
  onRunner,
  onOpenArtifact,
  openArtifact,
  onDraft,
  next,
}: {
  message: ConversationMessage;
  index: number;
  conversation: string;
  retry?: () => void;
  prepare?: (key: string) => void;
  last: boolean;
  /** The requests this answer shows a decision bar for: the latest answer that holds each (see `latestDecisions`). */
  decisions: ReadonlySet<string>;
  /** The conversation runs on the person's runner: its answers show no cost. */
  onRunner: boolean;
  onOpenArtifact?: (artifact: MessageArtifact) => void;
  openArtifact?: { id: string; version: number } | null;
  /** Puts a text a service's card suggests in the box (ADR 0353); false when the person is writing. */
  onDraft?: (text: string) => boolean;
  /** Under the last answer only: what the person may do next with it (S63-176). */
  next?: ReactNode;
}) {
  const { t } = useMessages();
  const sources = message.sources ?? [];
  // The notice of a finished task carries its sentence as a key (S63-110): said in the person's language.
  const text = sayPhrase(t, message.phrase, message.content);
  const citations = citationsOf(message.content);
  const prefix = `m${index}-`;
  const who = useId();
  return (
    <article aria-labelledby={who} className="group/msg flex justify-start gap-3 sm:gap-4" data-role="assistant" data-testid="answer">
      <Mark />
      <div className="min-w-0 flex-1 space-y-3">
        <h2 className="sr-only" id={who}>
          {t("ask.assistant")}
        </h2>
        <StepList steps={message.steps ?? []} settled />
        <MarkdownView prose text={text} sources={sources} idPrefix={prefix} sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
        <InterfaceCards conversation={conversation} interfaces={message.interfaces ?? []} onDraft={onDraft} />
        <ArtifactCards artifacts={message.artifacts ?? []} onOpen={onOpenArtifact} open={openArtifact} />
        <SourceList sources={sources} idPrefix={prefix} />
        <ReachLine reach={message.reach} />
        {(message.decisions ?? []).filter((d) => decisions.has(d.request)).map((d) => (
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
        <Stamp at={message.at} />
        <MessageActions
          copy={text}
          onRetry={retry}
          more={<AnswerDetails usage={message.usage} onRunner={onRunner} />}
          feedback={{ conversation, response: message.response }}
          always={last}
        />
        {next}
      </div>
    </article>
  );
}

/** The notes the API ends a message with for the model: what it attaches, then what it mentions (S63-170). */
const NOTES = ["\n\n[Files attached to this message.", "\n\n[Objects this message is about."];

/** What the person wrote, without those notes. One they quote, with prose after it, is theirs: the API's own rule
 * (`without_trailing_note`). */
export function spoken(content: string): string {
  const at = Math.max(...NOTES.map((note) => content.lastIndexOf(note)));
  const lines = content.slice(at + 2).split("\n").slice(1);
  if (at < 0 || lines.some((line) => line.trim() && !line.trimStart().startsWith("- "))) return content;
  return spoken(content.slice(0, at));
}

/**
 * What the person said: a soft bubble on the right, the images it attaches above it (S63-93), with Copy under
 * each (S63-135), and Edit and Try again under the last one.
 */
function Question({
  content,
  at,
  conversation,
  images = [],
  mentions,
  onEdit,
  onRetry,
}: {
  content: string;
  at?: string | null;
  conversation: string;
  images?: readonly string[];
  mentions?: readonly Mention[];
  onEdit?: () => void;
  onRetry?: () => void;
}) {
  const { t } = useMessages();
  const who = useId();
  // The bubble is tinted (`accent-soft`, with an `accent-line` rule): the neutral `surface-muted` is 1.2:1 on the
  // page in dark and 1.1:1 in light, too close to tell the person's words from the assistant's (`tests/ask-who-and-when`).
  return (
    <article aria-labelledby={who} className="group/msg flex flex-col items-end gap-1" data-role="user" data-testid="question">
      <h2 className="sr-only" id={who}>
        {t("ask.you")}
      </h2>
      <MessageImages conversation={conversation} ids={images} />
      <div className="ml-auto max-w-[85%] rounded-xl border border-primary-line bg-primary-subtle px-4 py-2.5 text-[15px] leading-6 break-words whitespace-pre-wrap text-ink">
        <Mentioned text={spoken(content)} mentions={mentions} />
      </div>
      {at && (
        <div className="flex justify-end">
          <Stamp at={at} />
        </div>
      )}
      <MessageActions copy={spoken(content)} onEdit={onEdit} onRetry={onRetry} align="end" />
    </article>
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
  after,
  onOpenArtifact,
  openArtifact,
}: {
  id: string;
  conversation: Conversation | undefined;
  after?: ReactNode;
  /** Previews an artifact an answer wrote (S95-03, ADR 0295); without it, the card only downloads. */
  onOpenArtifact?: (artifact: MessageArtifact) => void;
  /** The artifact and the version previewed now. */
  openArtifact?: { id: string; version: number } | null;
}) {
  const { t } = useMessages();
  const composer = useRef<ComposerHandle>(null);
  // A question written during the answer is the box's: it is told how the answer ended (ADR 0361 §7).
  const turn = useTurn(id, (ok) => composer.current?.ended(ok));
  const client = useQueryClient();
  const ticket = useFocusTicket(conversation);
  const [editing, setEditing] = useState(false);
  // An edit the API refused before its turn: the editor opens again on it, nothing is typed twice.
  const [refused, setRefused] = useState<{ text: string; mentions: Mention[] } | null>(null);
  const [dragging, setDragging] = useState(false);
  const [research, setResearch] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  // Shared with ConversationView (same key): the research the model proposes is offered here, so the side
  // panel shows the one-click card too.
  const actions = useQuery({ queryKey: ["conversation-actions", id], queryFn: () => assistantsApi.conversationActions(id) });
  const suggested = (actions.data?.items ?? []).filter((a) => a.status === "proposed" && isResearchProposal(a));
  // The mode (ADR 0361 §2) is the discussion's model and effort, written in one PATCH and kept on the conversation
  // (ADR 0255, ADR 0327): every turn after reads them, from any tab.
  const models = useConversationModels({ conversation: id });
  const [choiceError, setChoiceError] = useState<string | null>(null);
  async function choose(change: Partial<Choice>) {
    setChoiceError(null);
    try {
      client.setQueryData(["conversation", id], await assistantsApi.updateConversation(id, change));
      await client.invalidateQueries({ queryKey: ["conversation", id] });
    } catch (cause) {
      setChoiceError(isModelRefusal(cause) ? t("ask.modelRefused") : cause instanceof Error ? cause.message : t("ask.turnFailed"));
    }
  }
  async function extend(seenCap: number) {
    client.setQueryData(["conversation", id], await assistantsApi.extendConversation(id, seenCap));
    await client.invalidateQueries({ queryKey: ["conversation", id] });
  }
  const messages = conversation?.messages ?? [];
  // The notice a finished research posted carries its report (the API reads the quoted text onto it): it is
  // neither a question nor an answer.
  const kinds = messages.map((m) => (hasReport(m) ? "report" : m.role));
  const lastUser = kinds.lastIndexOf("user");
  const lastAnswer = kinds.lastIndexOf("assistant");
  // A Retry names nothing: the server keeps what the message it replaces names.
  const naming = turn.pendingMentions ?? (turn.replacing ? messages[lastUser]?.mentions : undefined);
  const asked =
    turn.pending !== null
      ? { text: turn.pending, mentions: naming }
      : lastUser >= 0
        ? { text: spoken(messages[lastUser]!.content), mentions: messages[lastUser]!.mentions }
        : undefined;
  const reportAfter = kinds.slice(Math.max(lastUser, lastAnswer) + 1).some((k) => k === "report");
  const shown = turn.replacing && lastUser >= 0 ? messages.slice(0, lastUser) : messages;
  const idle = !turn.busy && !turn.following;
  useLateDetails(id, idle && lastAnswer > lastUser ? messages[lastAnswer] : undefined);
  const decisionsShown = useMemo(() => latestDecisions(shown), [shown]);
  // S102-28: a turn its budget stopped says which cap, and what to do (extend it, next month, an administrator).
  const refusedFor = turn.budget ? budgetRefusalKey(turn.budget.cap, conversation?.budget) : null;

  // A turn this page did not start: follow it once per hold.
  const followed = useRef<string | null>(null);
  const lease = conversation?.turn_lease_until ?? null;
  useEffect(() => {
    if (!lease || !isHeld(conversation) || !idle || followed.current === lease) return;
    followed.current = lease;
    void turn.follow();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lease, idle]);

  // An empty discussion offers questions about what it is about (its ticket, its project, or everything).
  const empty = !!conversation && messages.length === 0 && idle && !turn.pending;
  const suggestions = useDiscussionSuggestions(conversation, empty);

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
    if (first.research) {
      // Research was on where it was written: the same job as with the switch here, which stays on if it fails.
      void startResearch(first.text).then((started) => {
        if (started) return;
        setResearch(true);
        composer.current?.giveBack(first.text, first.mentions);
      });
      return;
    }
    // A message the API refuses before its turn (a model that does not read the images, S63-93) goes back
    // to the box, as a typed one does: the home it was written on is gone.
    const { files, images = [], mentions } = first;
    const options = files.length || mentions ? { files, images, mentions } : undefined;
    void turn.send(first.text, options).then((started) => {
      if (started === false) composer.current?.giveBack(first.text, first.mentions);
    });
  });

  function prepare(key: string) {
    pin();
    void turn.send(t("ask.prepareMessage", { key }));
  }

  /** Research starts with the person's own gesture: the switch on, then Send. */
  async function startResearch(question: string): Promise<boolean> {
    setStartError(null);
    try {
      await assistantsApi.startConversationJob(id, { task: "research", question });
      setResearch(false);
      await client.invalidateQueries({ queryKey: jobsKey(id) });
      return true;
    } catch (cause) {
      setStartError(cause instanceof Error ? cause.message : t("ask.research.startFailed"));
      return false;
    }
  }

  function save(workItem: string) {
    pin();
    void turn.send(t("ask.research.saveMessage", { id: workItem }));
  }

  // The question in its own words, without the note the API added about its files; no `files`: the server keeps
  // those of the message it replaces.
  function retry(content: string, mentions?: Mention[]) {
    pin();
    setEditing(false);
    setRefused(null);
    return turn.send(spoken(content), { replaceLast: true, mentions });
  }

  // An edit names what its text still names, and keeps a mention the replaced text never wrote (sent by another client).
  function edit(text: string, named: Mention[], former: { content: string; mentions?: Mention[] }) {
    // Refused once, it names only what it writes: the person cannot remove what they do not see.
    const unwritten = refused ? [] : (former.mentions ?? []).filter((m) => !mentionsIn(spoken(former.content), [m]).length);
    const mentions = [...named, ...unwritten].slice(0, MENTIONS_MAX);
    // `[]` when the last one was removed: left out, the server would keep it.
    void retry(text, mentions.length || former.mentions?.length ? mentions : undefined).then((started) => {
      if (started !== false) return;
      setRefused({ text, mentions: named });
      setEditing(true);
    });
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
    <MentionOrg.Provider value={conversation?.org ?? undefined}>
    <MentionAbout.Provider value={focusOfConversation(conversation)}>
    {/* Dropping and pasting files on the thread are shortcuts; the box's + menu is the keyboard path. */}
    {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions */}
    <div
      className={cn("relative mx-auto flex w-full max-w-3xl flex-1 flex-col", dragging && "rounded-md outline-2 outline-offset-4 outline-primary outline-dashed")}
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
          if (hasReport(m)) {
            return <ReportSummary key={index} index={index} report={m.report} onSave={idle ? save : undefined} />;
          }
          const isLastUser = index === lastUser;
          const lastExchangeEnds = isLastUser && lastAnswer < lastUser;
          if (m.role === "note" && m.phrase?.key === STOPPED) {
            // A turn stopped before its answer (the person left, or stopped it): what it did, and Try again, which
            // sends the question again in its place (`replace_last`). Offered under the last question only.
            const again = index > lastUser && lastUser >= 0 && lastAnswer < lastUser && idle && !reportAfter;
            return (
              <div key={index} role="note" aria-label={t("ask.note")} data-testid="stopped-turn" className="space-y-2 rounded-md border border-line bg-surface-muted px-3 py-2 text-xs text-ink-muted">
                <StepList steps={m.steps ?? []} settled />
                <p>{sayPhrase(t, m.phrase, m.content)}</p>
                <AnswerDetails usage={m.usage} onRunner={conversation?.placement === "personal_runner"} />
                {again && (
                  <Button size="sm" onClick={() => retry(messages[lastUser]!.content)}>
                    {t("ask.retry")}
                  </Button>
                )}
              </div>
            );
          }
          if (m.role === "note") {
            return (
              <p key={index} role="note" aria-label={t("ask.note")} className="rounded-md border border-line bg-surface-muted px-3 py-2 text-xs text-ink-muted">
                {sayPhrase(t, m.phrase, m.content)}
              </p>
            );
          }
          if (m.role === "user") {
            if (editing && isLastUser)
              return (
                <Composer
                  key={index}
                  initial={refused?.text ?? spoken(m.content)}
                  focusOnMount
                  hint={false}
                  sendLabel={t("ask.editSend")}
                  onCancel={() => {
                    setEditing(false);
                    setRefused(null);
                  }}
                  assist={ComposerAssist}
                  initialMentions={refused?.mentions ?? m.mentions}
                  onSend={(text, options) => edit(text, options?.mentions ?? [], m)}
                />
              );
            return (
              <Question
                key={index}
                content={m.content}
                at={m.at}
                conversation={id}
                images={m.images}
                mentions={m.mentions}
                onEdit={isLastUser && idle && !reportAfter ? () => setEditing(true) : undefined}
                onRetry={isLastUser && idle && lastExchangeEnds && !reportAfter ? () => void retry(m.content) : undefined}
              />
            );
          }
          return (
            <Answer
              key={index}
              message={m}
              index={index}
              conversation={id}
              onOpenArtifact={onOpenArtifact}
              openArtifact={openArtifact}
              onDraft={(text) => composer.current?.draft(text) ?? false}
              onRunner={conversation?.placement === "personal_runner"}
              last={index === lastAnswer && idle}
              prepare={idle ? prepare : undefined}
              decisions={decisionsShown.get(index) ?? NO_DECISIONS}
              retry={index === lastAnswer && lastUser === lastAnswer - 1 && idle && !reportAfter ? () => retry(messages[lastUser]!.content) : undefined}
              next={
                // Not while an answer runs, nor after one that was stopped or failed (a later question, an error).
                conversation && index === lastAnswer && lastAnswer > lastUser && idle && !reportAfter && !turn.error ? (
                  <NextGestures
                    message={m}
                    conversation={conversation}
                    actions={actions.data?.items}
                    since={messages[lastUser]?.at}
                    onChoose={(text) => composer.current?.suggest(text)}
                  />
                ) : undefined
              }
            />
          );
        })}
        {turn.pending && <Question content={turn.pending} conversation={id} images={turn.pendingImages} mentions={naming} />}
        {(turn.busy || turn.following) && (
          <article className="flex gap-3 sm:gap-4" data-role="assistant" data-testid="answer-live">
            <Mark live={!turn.text} />
            <div className="min-w-0 flex-1 space-y-3">
              <h2 className="sr-only">{t("ask.assistant")}</h2>
              <StepList steps={turn.steps} />
              <ConnectCards links={connectLinksOfSteps(turn.steps)} />
              {turn.text ? (
                <MarkdownView prose text={turn.text} sources={turn.sources} idPrefix="live-" sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
              ) : (
                <Typing label={turn.following ? t("ask.following") : t("ask.thinking")} />
              )}
              <SourceList sources={turn.sources} idPrefix="live-" />
              <ReachLine reach={turn.reach} />
              {turn.since !== null && <LongAnswer since={turn.since} />}
            </div>
          </article>
        )}
      </div>
      {after}
      <ConnectCards
        links={withoutLinks(turn.missing, lastAnswer >= 0 && !turn.replacing ? answerLinks(messages[lastAnswer]!) : [])}
      />
      {suggested.map((a) => (
        <SuggestedResearch key={a.id} action={a} conversation={id} onDecided={() => void actions.refetch()} />
      ))}
      <ResearchCards id={id} />
      {turn.notice && idle && <UsageNotice says={turn.notice} />}
      {turn.usage && idle ? (
        <UsageCard usage={turn.usage} onGoOn={turn.goOn} onTakeBack={turn.takeBack} />
      ) : (
        turn.error && <ErrorNote>{refusedFor ? t(refusedFor) : turn.error}</ErrorNote>
      )}
      {startError && <ErrorNote>{startError}</ErrorNote>}
      <div ref={end} />
      {empty && (
        <SuggestionChips
          items={suggestions.data?.items ?? []}
          onChoose={(text) => composer.current?.suggest(text)}
        />
      )}
      {/* The thread fills the height it is given (the page under the top bar, the side panel): a short discussion
          leaves this space empty, so the box rests at the bottom as it does once the discussion is long. */}
      <div aria-hidden className="flex-1" />
      <Composer
        key={id}
        sticky
        ref={composer}
        assist={ComposerAssist}
        files={{ conversation: id, ticket }}
        kept={id}
        recall={asked}
        busy={turn.busy || turn.following}
        onStop={() => void turn.stop()}
        research={{ on: research, onChange: setResearch }}
        sources={{ conversation: id, returnTo: `/ask/${id}`, disabled: !idle }}
        onSend={(text, options) => {
          pin();
          if (options?.research) return startResearch(text);
          return turn.send(text, options?.files.length || options?.mentions ? options : undefined);
        }}
        tools={
          <>
            <ModeChip
              models={models.data}
              model={conversation?.model ?? null}
              effort={effortOf(conversation?.effort)}
              started={messages.length > 0}
              disabled={!idle}
              onChange={(change) => void choose(change)}
            />
          </>
        }
        above={
          <>
            {away && (
              <div className="pointer-events-none relative h-0">
                <button
                  type="button"
                  aria-label={t("ask.scrollToEnd")}
                  title={t("ask.scrollToEnd")}
                  onClick={toEnd}
                  className="pointer-events-auto absolute -top-14 left-1/2 inline-flex size-9 -translate-x-1/2 items-center justify-center rounded border border-line-strong bg-raised text-ink shadow-raised hover:bg-surface-muted"
                >
                  <ArrowDown size={16} aria-hidden />
                </button>
              </div>
            )}
            {idle && <PrepareAnswer onPrepare={prepare} />}
            <BudgetLine
              budget={conversation?.budget}
              onExtend={extend}
              labelOf={(name) => models.data?.items.find((m) => m.name === name)?.label ?? name}
            />
            {choiceError && (
              <p className="px-3 text-xs text-danger-text" role="alert">
                {choiceError}
              </p>
            )}
          </>
        }
      />
    </div>
    </MentionAbout.Provider>
    </MentionOrg.Provider>
  );
}
