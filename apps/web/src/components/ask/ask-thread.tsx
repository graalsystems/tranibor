// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { EffortSelect } from "@/components/effort-select";
import { MarkdownView } from "@/components/markdown-view";
import { Badge, Card, ErrorNote } from "@/components/ui";
import { citationsOf, connectLinksOf, connectLinksOfSteps } from "@/lib/assistants";
import { assistantsApi, type Conversation, type ConversationMessage } from "@/lib/assistants-api";
import { effortOf } from "@/lib/effort";
import { useMessages } from "@/lib/i18n";
import { hasReport, isResearchProposal } from "@/lib/research";
import { Composer } from "./composer";
import { takeFirstQuestion } from "./first-question";
import { isModelRefusal, ModelChip, useConversationModels } from "./model-chip";
import { SuggestionChips, useDiscussionSuggestions } from "./suggestions";
import { useFocusTicket } from "./use-focus-ticket";
import { PrepareAnswer } from "./prepare-answer";
import { DecisionInline } from "./decision-inline";
import { ConnectCards, withoutLinks } from "./connect-card";
import { AnswerDetails } from "./answer-details";
import { CopyButton, EditButton, Feedback, RetryButton } from "./message-actions";
import { ResearchCards, ReportSummary, SuggestedResearch, jobsKey } from "./research-card";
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

/** One answer: its steps, its text with numbered sources, the sources, its citations and its actions. */
function Answer({
  message,
  index,
  conversation,
  retry,
  prepare,
  decisions,
}: {
  message: ConversationMessage;
  index: number;
  conversation: string;
  retry?: () => void;
  prepare?: (key: string) => void;
  /** The requests this answer shows a decision bar for: the latest answer that holds each (see `latestDecisions`). */
  decisions: ReadonlySet<string>;
}) {
  const { t } = useMessages();
  const sources = message.sources ?? [];
  const citations = citationsOf(message.content);
  const prefix = `m${index}-`;
  return (
    <div className="space-y-2">
      <StepList steps={message.steps ?? []} settled />
      <MarkdownView text={message.content} sources={sources} idPrefix={prefix} sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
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
      <div className="flex flex-wrap items-center gap-1">
        <CopyButton text={message.content} />
        {retry && <RetryButton onRetry={retry} />}
        <AnswerDetails usage={message.usage} />
      </div>
      <Feedback conversation={conversation} response={message.response} />
    </div>
  );
}

/**
 * The discussion: what was said, the answer as it streams with what the assistant is doing, numbered sources,
 * copy, retry, edit the last question, stop, a thumb on every answer, and the box to write in. A turn that
 * another tab or replica runs is followed, or read again every 2 s while the conversation says it is held.
 */
export function AskThread({
  id,
  conversation,
  detach = false,
}: {
  id: string;
  conversation: Conversation | undefined;
  /** The turn survives the client (the side panel closes, the person navigates): ADR 0154 §4. */
  detach?: boolean;
}) {
  const { t } = useMessages();
  const turn = useTurn(id, { detach });
  const client = useQueryClient();
  const ticket = useFocusTicket(conversation);
  const [editing, setEditing] = useState(false);
  const [research, setResearch] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  // Shared with ConversationView (same key): the research the model proposes is offered here, so the side
  // panel shows the one-click card too.
  const actions = useQuery({ queryKey: ["conversation-actions", id], queryFn: () => assistantsApi.conversationActions(id) });
  const suggested = (actions.data?.items ?? []).filter((a) => a.status === "proposed" && isResearchProposal(a));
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
  // The model, as the effort (S63-92, ADR 0264): kept on the conversation, from its next turn on.
  const models = useConversationModels({ conversation: id });
  const [modelError, setModelError] = useState<string | null>(null);
  async function chooseModel(model: string | null) {
    setModelError(null);
    try {
      client.setQueryData(["conversation", id], await assistantsApi.updateConversation(id, { model }));
      await client.invalidateQueries({ queryKey: ["conversation", id] });
    } catch (cause) {
      setModelError(isModelRefusal(cause) ? t("ask.modelRefused") : cause instanceof Error ? cause.message : t("ask.turnFailed"));
    }
  }
  const messages = conversation?.messages ?? [];
  // The notice a finished research posted carries its report (the API reads the quoted text onto it): it is
  // neither a question nor an answer.
  const kinds = messages.map((m) => (hasReport(m) ? "report" : m.role));
  const lastUser = kinds.lastIndexOf("user");
  const lastAnswer = kinds.lastIndexOf("assistant");
  const reportAfter = kinds.slice(Math.max(lastUser, lastAnswer) + 1).some((k) => k === "report");
  const shown = turn.replacing && lastUser >= 0 ? messages.slice(0, lastUser) : messages;
  const idle = !turn.busy && !turn.following;
  const decisionsShown = useMemo(() => latestDecisions(shown), [shown]);

  // A turn this page did not start: follow it once per hold.
  const followed = useRef<string | null>(null);
  const lease = conversation?.turn_lease_until ?? null;
  useEffect(() => {
    if (!lease || !isHeld(conversation) || !idle || followed.current === lease) return;
    followed.current = lease;
    void turn.follow();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lease, idle]);

  // The question asked on the home is this discussion's first message: sent once, by the discussion's own page,
  // when the discussion is known to be empty. It is handed over in this tab's storage under the id the home just
  // created, never read from the address (`first-question.ts`): a link cannot send words in the person's name.
  const first = useRef(false);
  useEffect(() => {
    if (detach || first.current || !conversation || (conversation.messages?.length ?? 0) > 0 || !idle) return;
    first.current = true;
    const question = takeFirstQuestion(id);
    if (question) void turn.send(question);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversation, idle]);

  // An empty discussion offers questions about what it is about (its ticket, its project, or everything).
  const empty = !!conversation && messages.length === 0 && idle && !turn.pending;
  const suggestions = useDiscussionSuggestions(conversation, empty);

  // The end of the thread stays in view while it grows, unless the person scrolled up to read.
  const end = useRef<HTMLDivElement>(null);
  const { follow: pin } = useAutoScroll(end, `${shown.length}|${turn.pending ?? ""}|${turn.text.length}|${turn.steps.map((s) => s.state).join()}|${turn.sources.length}`);

  // The first message written on the Ask home (S63-90), handed over in memory: sent once, as if typed here.
  useFirstMessage(id, idle && !!conversation, (first) => {
    pin();
    void turn.send(first.text, first.files.length ? { files: first.files } : undefined);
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
    void turn.send(`Save the report of research ${workItem} to a ticket: propose it and I will confirm.`);
  }

  function retry(text: string) {
    pin();
    setEditing(false);
    void turn.send(text, { replaceLast: true });
  }

  return (
    <div className="space-y-4">
      <div className="space-y-4" aria-live="polite">
        {shown.map((m, index) => {
          if (hasReport(m)) {
            return <ReportSummary key={index} index={index} report={m.report} onSave={idle ? save : undefined} />;
          }
          const isLastUser = index === lastUser;
          const lastExchangeEnds = isLastUser && lastAnswer < lastUser;
          if (m.role === "note") {
            return (
              <p key={index} role="note" aria-label={t("ask.note")} className="rounded-md border border-line bg-surface-muted px-3 py-2 text-xs text-ink-muted">
                {m.content}
              </p>
            );
          }
          return (
            <Card key={index} padding="sm" eyebrow={m.role === "user" ? t("ask.you") : t("ask.assistant")}>
              {m.role === "user" ? (
                editing && isLastUser ? (
                  <Composer
                    initial={m.content}
                    focusOnMount
                    hint={false}
                    sendLabel={t("ask.editSend")}
                    onCancel={() => setEditing(false)}
                    onSend={retry}
                  />
                ) : (
                  <div className="space-y-2">
                    <p className="whitespace-pre-wrap text-sm">{m.content}</p>
                    {isLastUser && idle && !reportAfter && (
                      <div className="flex gap-1">
                        <EditButton onEdit={() => setEditing(true)} />
                        {lastExchangeEnds && !reportAfter && <RetryButton onRetry={() => retry(m.content)} />}
                      </div>
                    )}
                  </div>
                )
              ) : (
                <Answer
                  message={m}
                  index={index}
                  conversation={id}
                  prepare={idle ? prepare : undefined}
                  decisions={decisionsShown.get(index) ?? NO_DECISIONS}
                  retry={index === lastAnswer && lastUser === lastAnswer - 1 && idle && !reportAfter ? () => retry(messages[lastUser]!.content) : undefined}
                />
              )}
            </Card>
          );
        })}
        {turn.pending && (
          <Card padding="sm" eyebrow={t("ask.you")}>
            <p className="whitespace-pre-wrap text-sm">{turn.pending}</p>
          </Card>
        )}
        {(turn.busy || turn.following) && (
          <Card padding="sm" eyebrow={t("ask.assistant")}>
            <div className="space-y-2">
              <StepList steps={turn.steps} />
              <ConnectCards links={connectLinksOfSteps(turn.steps)} />
              {turn.text ? (
                <MarkdownView text={turn.text} sources={turn.sources} idPrefix="live-" sourceLabel={(n) => t("ask.sourceN", { n })} links="safe" />
              ) : (
                <p className="text-sm text-ink-muted">{turn.following ? t("ask.following") : t("ask.thinking")}</p>
              )}
              <SourceList sources={turn.sources} idPrefix="live-" />
              <ReachLine reach={turn.reach} />
            </div>
          </Card>
        )}
      </div>
      <ConnectCards
        links={withoutLinks(turn.missing, lastAnswer >= 0 && !turn.replacing ? answerLinks(messages[lastAnswer]!) : [])}
      />
      {suggested.map((a) => (
        <SuggestedResearch key={a.id} action={a} conversation={id} onDecided={() => void actions.refetch()} />
      ))}
      <ResearchCards id={id} />
      {turn.error && <ErrorNote>{turn.error}</ErrorNote>}
      {startError && <ErrorNote>{startError}</ErrorNote>}
      <div ref={end} />
      {empty && (
        <SuggestionChips
          items={suggestions.data?.items ?? []}
          onChoose={(text) => {
            pin();
            void turn.send(text);
          }}
        />
      )}
      {idle && <PrepareAnswer onPrepare={prepare} />}
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
        <span>{t("ask.effort")}</span>
        <div className="w-44">
          <EffortSelect
            label={t("ask.effort")}
            value={effortOf(conversation?.effort)}
            inherit={t("ask.effortAgents")}
            disabled={!idle}
            onChange={(effort) => void chooseEffort(effort)}
          />
        </div>
        {effortError && <span className="text-danger">{effortError}</span>}
        <ModelChip models={models.data} value={conversation?.model ?? null} disabled={!idle} onChange={(model) => void chooseModel(model)} />
        {modelError && <span className="text-danger">{modelError}</span>}
      </div>
      <Composer
        sticky
        files={{ conversation: id, ticket }}
        busy={turn.busy || turn.following}
        onStop={() => void turn.stop()}
        research={{ on: research, onChange: setResearch }}
        onSend={(text, options) => {
          pin();
          if (research) return startResearch(text);
          void turn.send(text, options?.files.length ? options : undefined);
        }}
      />
    </div>
  );
}
