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
  type TurnHandlers,
} from "@/lib/assistants-api";
import { askErrorCodeOf, askErrorKey, isBudgetRefusal, refusedCapOf } from "@/lib/ask-errors";
import { useMessages } from "@/lib/i18n";
import type { Mention } from "@/lib/mentions";
import { withSource } from "./source-list";
import { withStep } from "./step-list";

/** How often a turn that cannot be followed is looked at again. */
export const POLL_MS = 2000;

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
}

/** The budget refusal behind a code, kept so the thread can say which cap and what to do. */
function budgetOf(code: string | null | undefined, cap?: string | null): TurnView["budget"] {
  return isBudgetRefusal(code) ? { cap: cap ?? null } : null;
}

const IDLE: TurnView = {
  pending: null,
  pendingImages: [],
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
};

/**
 * One conversation's turn, from this page or from elsewhere: sends it (or replaces the last exchange),
 * shows its text, steps and sources as they stream, stops it, and follows a turn this page did not start.
 * When the turn cannot be followed (`GET .../events` answers 409: another replica runs it) the conversation
 * is read every 2 s while it says a turn holds it, and its steps are rebuilt from `messages[].steps`.
 * Every turn is sent `detach`ed (ADR 0154 §4): it keeps running on the server when this client goes away (another
 * discussion opened, the page reloaded, the tab closed), and is followed again when the discussion is shown. A turn
 * that died with its page cost the person the minutes and the money it had spent (found in production, 2026-12-21).
 */
export function useTurn(id: string): TurnView & {
  /** Resolves to false when the turn was refused before it started (nothing was said to the model). */
  send: (text: string, options?: { replaceLast?: boolean; files?: string[]; images?: string[]; mentions?: Mention[] }) => Promise<boolean>;
  stop: () => Promise<void>;
  follow: () => Promise<void>;
} {
  const client = useQueryClient();
  const { t, locale } = useMessages();
  const [view, setView] = useState<TurnView>(IDLE);
  const abort = useRef<AbortController | null>(null);
  const running = useRef(false);

  useEffect(() => () => abort.current?.abort(), []);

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
        const why = answer.status === "failed" ? (answer.error?.code ? t(askErrorKey(answer.error.code)) : t("ask.failed")) : null;
        setView((v) => ({
          ...v,
          error: why === null ? v.error : cost ? `${why} ${cost}` : why,
          budget: why === null ? v.budget : budgetOf(answer.error?.code),
          reach: answer.reach ?? null,
          missing: connectLinksOf(acc.text || answer.output_text || "", answer.missing_accounts ?? []),
        }));
      },
      onError: (_message, code, cap) => setView((v) => ({ ...v, error: t(askErrorKey(code)), budget: budgetOf(code, cap) })),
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

  const send = useCallback(
    async (text: string, { images = [], ...options }: { replaceLast?: boolean; files?: string[]; images?: string[]; mentions?: Mention[] } = {}) => {
      if (running.current) return false;
      running.current = true;
      const controller = new AbortController();
      abort.current = controller;
      setView({ ...IDLE, pending: text, pendingImages: images, pendingMentions: options.mentions, replacing: !!options.replaceLast, busy: true });
      try {
        await streamTurn(id, text, handlers({ text: "" }), controller.signal, { ...options, detach: true });
        return true;
      } catch (cause) {
        if (!(cause instanceof DOMException && cause.name === "AbortError")) {
          const code = askErrorCodeOf(cause);
          setView((v) => ({ ...v, error: t(askErrorKey(code)), budget: budgetOf(code, refusedCapOf(cause)) }));
        }
        // An answer the API refused (4xx) never started: the message may be given back to the box.
        return !(cause instanceof ApiError && cause.status >= 400 && cause.status < 500);
      } finally {
        running.current = false;
        setView((v) => ({ ...IDLE, error: v.error, budget: v.budget, missing: v.missing }));
        await settle();
      }
    },
    [handlers, id, settle, t],
  );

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
    if (running.current) return;
    running.current = true;
    const controller = new AbortController();
    abort.current = controller;
    setView({ ...IDLE, following: true });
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
        setView((v) => ({ ...v, error: t(askErrorKey(askErrorCodeOf(cause))) }));
      }
    } finally {
      running.current = false;
      setView((v) => ({ ...IDLE, error: v.error, budget: v.budget }));
      await settle();
    }
  }, [handlers, id, poll, settle, t]);

  const stop = useCallback(async () => {
    abort.current?.abort();
    try {
      await assistantsApi.cancelTurn(id);
    } catch {
      // the turn may have ended already: nothing to stop
    }
  }, [id]);

  return { ...view, send, stop, follow };
}
