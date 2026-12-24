// SPDX-License-Identifier: Apache-2.0
"use client";

import { unsentForAccount } from "@/lib/assistants";
import type { Conversation, ConversationAction, ConversationMessage } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { sourceTitle } from "./source-list";

/** Under this many characters an answer is a yes or a number: nothing to make a ticket or a document of. */
const SHORT = 200;
const TITLE_MAX = 48;

/**
 * The next gestures under the last answer (S63-176), three at most, read from what the console already has and
 * written by no model. Choosing one hands its sentence to `onChoose`, which fills the box and sends nothing
 * (ADR 0361 §3). None while something waits for the person. The thread decides the rest: a running, stopped or
 * failed answer has none.
 */
export function NextGestures({
  message,
  conversation,
  actions,
  since,
  onChoose,
}: {
  message: ConversationMessage;
  conversation: Conversation;
  /** The discussion's proposals; `undefined` while unread: whether one waits is not known yet. */
  actions: readonly ConversationAction[] | undefined;
  /** When the question this answers was sent: a ticket proposed since then is this answer's. */
  since: string | null | undefined;
  onChoose: (text: string) => void;
}) {
  const { t } = useMessages();
  const open = conversation.status === "open" || conversation.status === "idle";
  const waits = !actions || actions.some((a) => a.status === "proposed" || unsentForAccount(a) !== null);
  if (!open || waits || message.phrase || message.decisions?.length) return null;
  const long = message.content.length >= SHORT;
  const ticketed = actions.some((a) => a.operation === "create_work_item" && (!since || Date.parse(a.created_at) >= Date.parse(since)));
  const gestures: { label: string; text: string }[] = [];
  const add = (label: string, text = label) => gestures.push({ label, text });
  // A ticket is proposed by an installed assistant; a document is written by the house one only (`ask`).
  if (long && !ticketed && conversation.assistant) add(t("ask.next.ticket"));
  if (long && !message.artifacts?.length && conversation.assistant === "ask") add(t("ask.next.document"));
  // The first source the answer cites as `[n]`: one it read without citing says nothing of what it wrote.
  const cited = Array.from(message.content.matchAll(/\[(\d+)\]/g), (m) => message.sources?.find((s) => s.n === Number(m[1]))).find(Boolean);
  if (cited) {
    const title = sourceTitle(cited, t);
    const short = title.length > TITLE_MAX ? `${title.slice(0, TITLE_MAX - 1).trimEnd()}…` : title;
    add(t("ask.next.look", { title: short }), t("ask.next.look", { title }));
  }
  if (gestures.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={t("ask.next.label")} data-testid="next-gestures">
      {gestures.map((g) => (
        <li key={g.label} className="max-w-full">
          <button
            type="button"
            onClick={() => onChoose(g.text)}
            className="max-w-full rounded-pill border border-line px-2.5 py-1 text-left text-xs break-words text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:min-h-11"
          >
            {g.label}
          </button>
        </li>
      ))}
    </ul>
  );
}
