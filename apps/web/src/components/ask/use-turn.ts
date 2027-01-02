// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { connectLinksOf, type ConnectLink } from "@/lib/assistants";
import { ApiError } from "@/lib/api";
import {
  assistantsApi,
  followTurn,
  streamTurn,
  type AgentReach,
  type AgentSource,
  type AgentStep,
  type Conversation,
  type ConversationAction,
  type ConversationMessage,
  type TurnHandlers,
  type UsageReason,
  type UsageRefusal,
  usageRefusalOf,
} from "@/lib/assistants-api";
import { askErrorCodeOf, askErrorKey, isBudgetRefusal, refusedCapOf } from "@/lib/ask-errors";
import { useMessages } from "@/lib/i18n";
import type { Mention } from "@/lib/mentions";
import { hasReport } from "@/lib/research";
import { withSource } from "./source-list";
import { withStep } from "./step-list";

/** How often a turn that cannot be followed is looked at again. */
export const POLL_MS = 2000;

/** How long the server holds a conversation for one turn (the API's `LEASE_S`): a turn started that long before its lease ends. */
export const LEASE_MS = 1_800_000;

/**
 * When the running turn started: the question's own time when the conversation already has it, else from the
 * lease, taken once when the turn is claimed; else unknown.
 */
export function startOf(conversation: Conversation | undefined, now = Date.now()): number | null {
  const last = conversation?.messages?.at(-1);
  if (last?.role === "user" && last.at) return Date.parse(last.at);
  const at = Date.parse(conversation?.turn_lease_until ?? "") - LEASE_MS;
  return at <= now && now - at < LEASE_MS ? at : null;
}

/** The last thing said, the platform's notes and reports aside. */
const lastSaid = (conversation: Conversation | undefined) => conversation?.messages?.filter((m) => m.role !== "note" && !hasReport(m)).at(-1);

const identity = (m: ConversationMessage | undefined) => m && JSON.stringify([m.response, m.at, m.content]);

/** True while the conversation says a turn holds it. */
export function isHeld(conversation: Pick<Conversation, "turn_lease_until"> | undefined): boolean {
  const until = conversation?.turn_lease_until;
  return !!until && Date.parse(until) > Date.now();
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

export interface TurnView {
  /** What the person just said, shown before the server has it. */
  pending: string | null;
  /** The images that message attaches (S63-93), shown with it before the server has it. */
  pendingImages: string[];
  /** The objects it names with `@`. */
  pendingMentions?: Mention[];
  /** When the turn started (epoch ms), when this page or the conversation knows it. */
  since: number | null;
  /** True when this turn replaces the last exchange. */
  replacing: boolean;
  text: string;
  steps: AgentStep[];
  sources: AgentSource[];
  /** What the turn read, counted by the server, once it is done. */
  reach: AgentReach | null;
  busy: boolean;
  /** A turn of another tab or replica is being followed or polled. */
  following: boolean;
  error: string | null;
  /** S102-28: the error is the turn's budget; `cap` is the one the server named, if it named one. */
  budget: { cap: string | null } | null;
  missing: ConnectLink[];
  /** A usage rule stopped this message before the model (ADR 0406); with `confirm`, it waits for the person. */
  usage: { text: string; says: string; confirm: boolean } | null;
  /** What a usage rule says beside the last answer. */
  notice: string | null;
}

interface SendOptions {
  replaceLast?: boolean;
  files?: string[];
  images?: string[];
  mentions?: Mention[];
  usageAck?: { ack: string; reason?: UsageReason };
}

/** The budget refusal behind a code, kept so the thread can say which cap and what to do. */
function budgetOf(code: string | null | undefined, cap?: string | null): TurnView["budget"] {
  return isBudgetRefusal(code) ? { cap: cap ?? null } : null;
}

const IDLE: TurnView = {
  pending: null,
  pendingImages: [],
  since: null,
  replacing: false,
  text: "",
  steps: [],
  sources: [],
  reach: null,
  busy: false,
  following: false,
  error: null,
  budget: null,
  missing: [],
  usage: null,
  notice: null,
};

/**
 * One conversation's turn, from this page or from elsewhere: sends it (or replaces the last exchange),
 * shows its text, steps and sources as they stream, stops it, and follows a turn this page did not start.
 * When the turn cannot be followed (`GET .../events` answers 409: another replica runs it) the conversation
 * is read every 2 s while it says a turn holds it, and its steps are rebuilt from `messages[].steps`.
 * Every turn is sent `detach`ed (ADR 0154 §4): it keeps running on the server when this client goes away (another
 * discussion opened, the page reloaded, the tab closed), and is followed again when the discussion is shown. A turn
 * that died with its page cost the person the minutes and the money it had spent (found in production, 2026-12-21).
 *
 * `onEnd` is told once a turn is over and the conversation read again: `true` only when it left a new answer that
 * asks the person for no decision; `false` when it failed, was stopped or refused, or waits for one.
 */
export function useTurn(
  id: string,
  onEnd?: (ok: boolean) => void,
): TurnView & {
  /**
   * Resolves to false when the turn was refused before it started (nothing was said to the model). A message a
   * usage rule asks to confirm resolves once the person has chosen: `goOn` sends it, `takeBack` gives it back.
   */
  send: (text: string, options?: SendOptions) => Promise<boolean>;
  goOn: (reason?: UsageReason) => void;
  takeBack: () => void;
  stop: () => Promise<void>;
  follow: () => Promise<void>;
} {
  const client = useQueryClient();
  const { t, locale } = useMessages();
  const [view, setView] = useState<TurnView>(IDLE);
  const abort = useRef<AbortController | null>(null);
  const running = useRef(false);
  // The read that follows a sent turn, while it is under way: what the cache says of a lease is stale until then.
  const settling = useRef<Promise<void> | null>(null);
  // The turn under way failed (said by the stream or by the API), or the person stopped it.
  const bad = useRef(false);
  // The usage rule that stopped the message being sent, and what the person's choice about it does.
  const ruled = useRef<UsageRefusal | null>(null);
  const choice = useRef<((goOn: boolean, reason?: UsageReason) => void) | null>(null);
  const shown = useRef({ id, onEnd });
  useEffect(() => {
    shown.current = { id, onEnd };
  });

  useEffect(() => () => abort.current?.abort(), []);

  const report = useCallback(
    (before: ConversationMessage | undefined) => {
      // Another discussion is shown by now: this end is not its box's.
      if (shown.current.id !== id) return;
      let ok = !bad.current;
      if (ok) {
        const conversation = client.getQueryData<Conversation>(["conversation", id]);
        // The stream was lost but the turn goes on: it is followed, and reported then.
        if (isHeld(conversation)) return;
        const last = lastSaid(conversation);
        const proposed = client.getQueryData<{ items: ConversationAction[] }>(["conversation-actions", id])?.items ?? [];
        ok =
          last?.role === "assistant" &&
          identity(last) !== identity(before) &&
          !last.decisions?.length &&
          !proposed.some((a) => a.status === "proposed" && (!before?.at || Date.parse(a.created_at) > Date.parse(before.at)));
      }
      shown.current.onEnd?.(ok);
    },
    [client, id],
  );

  const settle = useCallback(async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["conversation", id] }),
      client.invalidateQueries({ queryKey: ["conversation-actions", id] }),
      client.invalidateQueries({ queryKey: ["assistant-memory"] }),
      // "Your discussions about this" lists this discussion (its title, its last activity) once a turn has run.
      client.invalidateQueries({ queryKey: ["discussions-about"] }),
    ]);
  }, [client, id]);

  const handlers = useCallback(
    (acc: { text: string }): TurnHandlers => ({
      onDelta: (chunk) => {
        acc.text += chunk;
        setView((v) => ({ ...v, text: acc.text }));
      },
      onDone: (answer) => {
        const spent = answer.turn_usage;
        // S63-161: a turn that spent and gave nothing says what it cost (no figure on a person's own account).
        const cost =
          spent?.without_result && spent.cost_usd != null && !spent.credential
            ? t("ask.detailsWithoutResult", {
                cost: new Intl.NumberFormat(locale, { style: "currency", currency: "USD", maximumFractionDigits: 4 }).format(spent.cost_usd),
              })
            : null;
        if (answer.status !== "completed") bad.current = true;
        const why = answer.status === "failed" ? (answer.error?.code ? t(askErrorKey(answer.error.code)) : t("ask.failed")) : null;
        setView((v) => ({
          ...v,
          error: why === null ? v.error : cost ? `${why} ${cost}` : why,
          budget: why === null ? v.budget : budgetOf(answer.error?.code),
          reach: answer.reach ?? null,
          missing: connectLinksOf(acc.text || answer.output_text || "", answer.missing_accounts ?? []),
          notice: answer.usage_notice?.says ?? null,
        }));
      },
      onError: (_message, code, cap, usage) => {
        bad.current = true;
        ruled.current = usage ?? null;
        setView((v) => ({ ...v, error: t(askErrorKey(code)), budget: budgetOf(code, cap) }));
      },
      // What streamed before a tool was called is the model's working, not its answer: the stored conversation
      // leaves it out too (found in production, 2026-12-17: "The routes themselves must be in app.py.").
      onStep: (step) => {
        acc.text = "";
        setView((v) => ({ ...v, text: "", steps: withStep(v.steps, step) }));
      },
      onSource: (source) => setView((v) => ({ ...v, sources: withSource(v.sources, source) })),
      onProposal: () => void client.invalidateQueries({ queryKey: ["conversation-actions", id] }),
    }),
    [client, id, t, locale],
  );

  const sendOnce = useCallback(
    async (text: string, { images = [], ...options }: SendOptions) => {
      running.current = true;
      ruled.current = null;
      const controller = new AbortController();
      abort.current = controller;
      bad.current = false;
      const before = lastSaid(client.getQueryData<Conversation>(["conversation", id]));
      setView({ ...IDLE, pending: text, pendingImages: images, pendingMentions: options.mentions, since: Date.now(), replacing: !!options.replaceLast, busy: true });
      try {
        await streamTurn(id, text, handlers({ text: "" }), controller.signal, { ...options, detach: true });
        return true;
      } catch (cause) {
        if (!(cause instanceof DOMException && cause.name === "AbortError")) {
          const code = askErrorCodeOf(cause);
          if (cause instanceof ApiError) ruled.current = usageRefusalOf((cause.problem as { usage?: unknown }).usage) ?? null;
          setView((v) => ({ ...v, error: t(askErrorKey(code)), budget: budgetOf(code, refusedCapOf(cause)) }));
        }
        // An answer the API refused (4xx) never started: the message may be given back to the box.
        const refused = cause instanceof ApiError && cause.status >= 400 && cause.status < 500;
        if (refused) bad.current = true;
        return !refused;
      } finally {
        running.current = false;
        const usage = ruled.current && { text, says: ruled.current.says, confirm: !!ruled.current.ack };
        setView((v) => ({ ...IDLE, error: v.error, budget: v.budget, missing: v.missing, notice: v.notice, usage }));
        settling.current = settle();
        await settling.current;
        settling.current = null;
        report(before);
      }
    },
    [client, handlers, id, report, settle, t],
  );

  const send = useCallback(
    async (text: string, options: SendOptions = {}): Promise<boolean> => {
      if (running.current) return false;
      // Another message: the one that waited for a choice is given up.
      choice.current = null;
      let terms = options;
      for (;;) {
        const started = await sendOnce(text, terms);
        const rule = ruled.current as UsageRefusal | null;
        if (!rule) return started;
        const { ack } = rule;
        if (!ack) return false;
        const chosen = await new Promise<{ goOn: boolean; reason?: UsageReason }>((resolve) => {
          choice.current = (goOn, reason) => resolve({ goOn, reason });
        });
        choice.current = null;
        if (!chosen.goOn) {
          setView((v) => ({ ...v, usage: null, error: null }));
          return false;
        }
        terms = { ...options, usageAck: { ack, ...(chosen.reason ? { reason: chosen.reason } : {}) } };
      }
    },
    [sendOnce],
  );
  const goOn = useCallback((reason?: UsageReason) => {
    if (!running.current) choice.current?.(true, reason);
  }, []);
  const takeBack = useCallback(() => choice.current?.(false), []);

  const poll = useCallback(
    async (signal: AbortSignal) => {
      while (!signal.aborted) {
        const conversation = await assistantsApi.conversation(id);
        client.setQueryData(["conversation", id], conversation);
        if (!isHeld(conversation)) return;
        await sleep(POLL_MS, signal);
      }
    },
    [client, id],
  );

  const follow = useCallback(async () => {
    const read = settling.current;
    if (read) {
      // A conversation read again during the turn still shows its lease: following it would hold this page busy
      // as the turn's end is told, and the waiting question could not be sent.
      await read;
      if (!isHeld(client.getQueryData<Conversation>(["conversation", id]))) return;
    }
    if (running.current) return;
    running.current = true;
    const controller = new AbortController();
    abort.current = controller;
    bad.current = false;
    const conversation = client.getQueryData<Conversation>(["conversation", id]);
    const before = lastSaid(conversation);
    setView({ ...IDLE, following: true, since: startOf(conversation) });
    try {
      try {
        await followTurn(id, handlers({ text: "" }), controller.signal);
      } catch (cause) {
        if (!(cause instanceof ApiError && cause.status === 409)) throw cause;
        // Another replica runs the turn: read the conversation again until it lets go of it.
        await poll(controller.signal);
      }
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        bad.current = true;
        setView((v) => ({ ...v, error: t(askErrorKey(askErrorCodeOf(cause))) }));
      }
    } finally {
      running.current = false;
      setView((v) => ({ ...IDLE, error: v.error, budget: v.budget }));
      await settle();
      report(before);
    }
  }, [client, handlers, id, poll, report, settle, t]);

  const stop = useCallback(async () => {
    bad.current = true;
    abort.current?.abort();
    try {
      await assistantsApi.cancelTurn(id);
    } catch {
      // the turn may have ended already: nothing to stop
    }
  }, [id]);

  return { ...view, send, goOn, takeBack, stop, follow };
}
