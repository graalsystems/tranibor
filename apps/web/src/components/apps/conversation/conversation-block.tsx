// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The block `conversation` (S112-46): the messages, a field and the microphone. The answer is read again on
 * the app's signal. A proposed gesture is a card as any screen draws it, taken by the same route. The text is
 * Markdown without HTML, and the only links drawn are those to this app's screens.
 */
import type { AppBlock, AppConversation, MyApp } from "@tranibor/contracts/api";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { CardList } from "@/components/apps/blocks/card-list";
import { ANYWHERE } from "@/components/apps/blocks/parts";
import { DictateButton } from "@/components/apps/start/dictate-button";
import { markdownBlocks, type MarkdownContext } from "@/components/markdown-blocks";
import { buttonClasses, Textarea } from "@/components/ui-base";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { canRecord, useDictation } from "@/lib/apps/dictation";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { useTick } from "@/lib/apps/session";
import { cn } from "@/lib/cn";
import { appStoredName } from "@/lib/stored-names";
import type { AppBlockProps } from "../registry";

/** When no signal comes, an answer being written is still read. */
export const LOOK_EVERY_MS = 4000;
type Proposal = NonNullable<AppConversation["messages"][number]["cards"]>[number];

/** The contract's `AppMessage.text`. */
const MOST_LETTERS = 8000;

const REFUSED: Record<string, AppMessageKey> = {
  budget_exhausted: "appsConversation.spent",
  turn_limit_reached: "appsConversation.full",
  conversation_closed: "appsConversation.full",
  assistant_unavailable: "appsConversation.unavailable",
  turn_running: "appsConversation.running",
};

/** The id of the discussion this browser goes on with; storage that refuses costs only that. */
function kept(name: string, value?: string | null): string | null {
  try {
    if (value === undefined) return window.localStorage.getItem(name);
    if (value === null) window.localStorage.removeItem(name);
    else window.localStorage.setItem(name, value);
  } catch {
    // private browsing: the discussion lasts as long as the page
  }
  return value ?? null;
}

function Said({ text, org, app }: { text: string; org: string; app: MyApp }) {
  const screens = new Set(
    app.screens.map((screen) => `/a/${org}/${app.slug}/s/${screen.id}`),
  );
  const context: MarkdownContext = {
    link: (url, label, key) =>
      screens.has(url) ? (
        <Link key={key} href={url} className="underline">
          {label}
        </Link>
      ) : null,
    idPrefix: "",
    sourceLabel: String,
    prose: false,
  };
  return (
    <div dir="auto" className={cn("space-y-3 text-base", ANYWHERE)}>
      {markdownBlocks(text.replace(/!(?=\[)/g, ""), context)}
    </div>
  );
}

function Proposed({ org, app, proposed }: { org: string; app: MyApp; proposed: Proposal }) {
  const { t } = useAppMessages();
  const block: AppBlock = {
    id: proposed.block,
    type: "list",
    title: "",
    empty: t("appsConversation.cardDone"),
    cards: [proposed.card],
  };
  return <CardList org={org} app={app} screen={proposed.screen} block={block} />;
}

export function ConversationBlock({ org, app, screen, block }: AppBlockProps) {
  const { t } = useAppMessages();
  const tick = useTick();
  const name = appStoredName(org, app.slug, `conversation.${screen}.${block.id}`);
  const [conversation, setConversation] = useState<AppConversation | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<AppMessageKey | null>(null);
  const id = useRef<string | null>(null);
  const inFlight = useRef(false);

  const read = useCallback(async () => {
    const wanted = id.current;
    if (!wanted) return;
    try {
      const found = await appApi.conversation(org, app.slug, wanted);
      if (id.current !== wanted) return;
      setConversation(found);
      setFailure((now) => (now === "appsConversation.unread" ? null : now));
    } catch (error) {
      if (id.current !== wanted) return;
      if (error instanceof ApiError && error.status === 404) {
        id.current = null;
        kept(name, null);
        setConversation(null);
      } else setFailure("appsConversation.unread");
    }
  }, [org, app.slug, name]);

  useEffect(() => {
    id.current ??= kept(name);
    void read();
  }, [name, read, tick]);

  const answering = conversation?.answering ?? false;
  useEffect(() => {
    if (!answering) return;
    const timer = setInterval(() => void read(), LOOK_EVERY_MS);
    return () => clearInterval(timer);
  }, [answering, read]);

  const dictation = useDictation(
    (recording, fileName) => appApi.transcribe(org, app.slug, recording, fileName),
    (heard) => setText((now) => (now.trim() ? `${now.trimEnd()}\n${heard}` : heard)),
  );
  const microphone = app.features.includes("transcription") && canRecord();

  const startAnew = () => {
    id.current = null;
    kept(name, null);
    setConversation(null);
    setFailure(null);
  };

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const said = text.trim();
    // A ref, not the state: two taps arrive before the button is drawn disabled.
    if (!said || inFlight.current || answering || dictation.state !== "idle") return;
    inFlight.current = true;
    setSending(true);
    setFailure(null);
    try {
      if (!id.current) {
        const opened = await appApi.startConversation(org, app.slug, { screen, block: block.id });
        id.current = opened.id;
        kept(name, opened.id);
      }
      setConversation(await appApi.sendMessage(org, app.slug, id.current, { text: said }));
      setText("");
    } catch (error) {
      const api = error instanceof ApiError ? error : null;
      // No answer came back: the message may be there, so nothing says it was not sent.
      if (!api || api.status >= 500) {
        setFailure("appsConversation.unsure");
        void read();
      } else setFailure(REFUSED[api.problem.code ?? ""] ?? "appsConversation.refused");
    } finally {
      inFlight.current = false;
      setSending(false);
    }
  };

  const messages = conversation?.messages ?? [];
  const unanswered = !answering && messages.at(-1)?.role === "person";

  return (
    <section className="space-y-3" aria-label={block.assistant?.name}>
      <h2 className={cn("text-lg font-semibold text-ink", ANYWHERE)}>
        <bdi>{block.assistant?.name}</bdi>
      </h2>
      {messages.length === 0 && block.assistant?.welcome && (
        <Said text={block.assistant.welcome} org={org} app={app} />
      )}
      <ul className="space-y-3" aria-label={block.assistant?.name}>
        {messages.map((message, at) => (
          <li key={`${at}-${message.at}`} className="space-y-2">
            <p className="text-sm text-ink-muted">
              <bdi>
                {message.role === "person" ? t("appsConversation.you") : block.assistant?.name}
              </bdi>
            </p>
            <div
              className={cn(
                "rounded-lg p-3 text-ink",
                message.role === "person" ? "ml-6 bg-primary-subtle" : "bg-surface-muted",
              )}
            >
              <Said text={message.text} org={org} app={app} />
            </div>
            {message.cards?.map((proposed) => (
              <Proposed
                key={`${proposed.screen}/${proposed.block}/${proposed.card.item}`}
                org={org}
                app={app}
                proposed={proposed}
              />
            ))}
          </li>
        ))}
      </ul>
      <p role="status" className="text-sm text-ink-muted">
        {answering ? t("appsConversation.answering") : ""}
      </p>
      {(failure || unanswered) && (
        <div role="alert" className="space-y-2 text-sm text-danger-text">
          <p>{t(failure ?? "appsConversation.noAnswer")}</p>
          {(failure === "appsConversation.unsure" || failure === "appsConversation.unread") && (
            <button type="button" className={buttonClasses("secondary", "lg", "min-h-12")} onClick={() => void read()}>
              {t("appsConversation.lookAgain")}
            </button>
          )}
        </div>
      )}
      <form onSubmit={(event) => void send(event)} className="space-y-2">
        <label className="block text-sm font-medium text-ink">
          {t("appsConversation.message")}
          <Textarea
            dir="auto"
            rows={3}
            maxLength={MOST_LETTERS}
            value={text}
            onChange={(event) => setText(event.target.value)}
            className="mt-1 text-base font-normal"
          />
        </label>
        {microphone && <DictateButton dictation={dictation} disabled={sending} />}
        <button
          type="submit"
          className={buttonClasses("accent", "lg", "min-h-12 w-full")}
          disabled={!text.trim() || sending || answering || dictation.state !== "idle"}
        >
          {t("appsConversation.send")}
        </button>
        {messages.length > 0 && (
          <button
            type="button"
            className={buttonClasses("secondary", "lg", "min-h-12 w-full")}
            disabled={sending}
            onClick={startAnew}
          >
            {t("appsConversation.newOne")}
          </button>
        )}
      </form>
    </section>
  );
}
