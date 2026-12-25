// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ConversationAction, ConversationInterfaceOpened, MessageInterface } from "@tranibor/contracts/api";
import { ChevronDown, ChevronRight, Maximize2, Minimize2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { ProposalCard } from "@/components/ask/proposal-card";
import { Button } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { HEIGHT, InterfaceBridge, lookOf, type DisplayMode } from "@/lib/interface-bridge";
import { hold } from "@/lib/interface-held";
import { useKeptFocus } from "@/lib/kept-focus";
import { ALLOW } from "@/lib/pages";

/** How long an interface may take to say it is there before the card says that it did not start. */
const START_MS = 20_000;

/** The shell keeps its origin, which its policy and the page's name; the page it holds has none. */
const SHELL_SANDBOX = "allow-scripts allow-same-origin allow-forms";

/** The reasons the console words; any other is said with the server's own sentence. */
const REASONS = ["interfaces_off", "no_browser_session", "no_content_origin", "too_many", "interface_unreadable"] as const;
type Reason = (typeof REASONS)[number];
const isReason = (code: unknown): code is Reason => REASONS.includes(code as Reason);

/** What waits for the person under the card: one thing at a time, in the console's own words. */
type Waiting =
  | { kind: "link"; url: string; settle: (agreed: boolean) => void; leave: () => void }
  | { kind: "write"; action: ConversationAction; settle: (done: ConversationAction | null) => void; leave: () => void };

/**
 * An MCP server's own interface for a call of an answer (MCP Apps, ADR 0353): the card a service draws of its result,
 * in the discussion.
 *
 * The frame holds the content host's shell, whose own frame holds the server's page in an opaque origin
 * (`sandbox="allow-scripts allow-forms"`), under a policy that names the approved domains alone. The page is asked for
 * when the card comes into view, and once: folding the card or widening it moves no frame, so the person's place in it
 * is kept. Everything the page asks of the console goes through `lib/interface-bridge.ts`. A link and a write are
 * decided by the person in the console's own controls, outside the frame, where the page draws nothing. The keyboard is
 * the page's only while the person is in it, as for a page a model wrote (`lib/kept-focus.ts`): what they type in their
 * message is not the service's. Only then may it cover the console or put a text in their box.
 */
export function InterfaceCard({
  conversation,
  shown,
  onDraft,
}: {
  conversation: string;
  shown: MessageInterface;
  /** Puts a text in the person's box; false when it already holds one. */
  onDraft?: (text: string) => boolean;
}) {
  const { t } = useMessages();
  const [folded, setFolded] = useState(false);
  const [mode, setMode] = useState<DisplayMode>("inline");
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === "undefined");
  const [round, setRound] = useState(0);
  const root = useRef<HTMLElement>(null);
  const body = useId();

  useEffect(() => {
    const element = root.current;
    if (seen || !element) return;
    const observer = new IntersectionObserver((entries) => entries.some((entry) => entry.isIntersecting) && setSeen(true), { rootMargin: "200px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, [seen]);

  useEffect(() => {
    if (mode !== "fullscreen") return;
    const leave = (event: KeyboardEvent) => event.key === "Escape" && setMode("inline");
    window.addEventListener("keydown", leave);
    return () => window.removeEventListener("keydown", leave);
  }, [mode]);

  const opened = useQuery({
    queryKey: ["conversation-interface", conversation, shown.id, round],
    queryFn: () => assistantsApi.openInterface(conversation, shown.id),
    enabled: seen && !folded,
    // An address opens one frame for five minutes: never read again, never kept.
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const problem = opened.error instanceof ApiError ? opened.error.problem : null;
  const code: unknown = problem?.code;
  const connect = (problem as { connect_url?: unknown } | null)?.connect_url;
  const wide = mode === "fullscreen";

  return (
    <section
      ref={root}
      aria-label={t("interface.of", { title: shown.title, name: shown.connector_title })}
      className={cn(
        "overflow-hidden border border-line bg-raised",
        wide ? "fixed inset-0 z-50 flex flex-col" : "rounded-md",
      )}
      data-testid="interface-card"
    >
      <header className="flex items-center gap-2 border-b border-line px-3 py-1.5 text-xs text-ink-muted">
        <button
          type="button"
          aria-expanded={!folded}
          aria-controls={body}
          onClick={() => {
            setFolded((now) => !now);
            setMode("inline");
          }}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left hover:text-ink"
        >
          {folded ? <ChevronRight size={14} aria-hidden /> : <ChevronDown size={14} aria-hidden />}
          <span className="truncate" data-verbatim>
            {shown.connector_title} · {shown.title}
          </span>
        </button>
        {!folded && opened.data && (
          <button
            type="button"
            aria-label={t(wide ? "interface.reduce" : "interface.widen")}
            title={t(wide ? "interface.reduce" : "interface.widen")}
            onClick={() => setMode(wide ? "inline" : "fullscreen")}
            className="inline-flex size-7 items-center justify-center rounded hover:bg-surface-muted hover:text-ink"
          >
            {wide ? <Minimize2 size={14} aria-hidden /> : <Maximize2 size={14} aria-hidden />}
          </button>
        )}
      </header>
      {/* Hidden, never removed: a folded card keeps its frame and what the person did in it. */}
      <div id={body} hidden={folded} className={cn(!folded && wide && "flex min-h-0 flex-1 flex-col")}>
        {opened.error ? (
          <div role="status" className="flex flex-wrap items-center gap-3 p-3 text-sm" data-testid="interface-refused">
            <p className="min-w-0 flex-1">{isReason(code) ? t(`interface.refused.${code}`) : opened.error.message}</p>
            {typeof connect === "string" && connect.startsWith("/") && (
              <Link href={connect} className="text-primary-text underline">
                {t("ask.connectAction", { name: shown.connector_title })}
              </Link>
            )}
            <Button size="sm" onClick={() => setRound((n) => n + 1)}>
              {t("interface.again")}
            </Button>
          </div>
        ) : opened.data ? (
          <InterfaceFrame
            key={opened.data.url}
            conversation={conversation}
            shown={shown}
            opened={opened.data}
            mode={mode}
            onMode={setMode}
            onDraft={onDraft}
            onAgain={() => setRound((n) => n + 1)}
          />
        ) : (
          <p className="p-3 text-sm text-ink-muted" style={{ minHeight: HEIGHT.min }}>
            {t("interface.opening")}
          </p>
        )}
      </div>
    </section>
  );
}

function InterfaceFrame({
  conversation,
  shown,
  opened,
  mode,
  onMode,
  onDraft,
  onAgain,
}: {
  conversation: string;
  shown: MessageInterface;
  opened: ConversationInterfaceOpened;
  mode: DisplayMode;
  onMode: (mode: DisplayMode) => void;
  onDraft?: (text: string) => boolean;
  onAgain: () => void;
}) {
  const { t, locale } = useMessages();
  const client = useQueryClient();
  const frame = useRef<HTMLIFrameElement>(null);
  const bridge = useRef<InterfaceBridge | null>(null);
  const [height, setHeight] = useState<number>(HEIGHT.start);
  const [state, setState] = useState<"starting" | "ready" | "silent" | "stopped" | "keyboard">("starting");
  const ended = state === "stopped" || state === "keyboard";
  const cover = useRef<HTMLButtonElement>(null);
  const past = useRef<HTMLDivElement>(null);
  /** Ends the conversation with the page, and what it was waiting for. */
  const end = useRef<() => void>(() => undefined);
  const { inside, enter } = useKeptFocus({
    frame,
    cover,
    after: past,
    running: !ended,
    onTaken: () => {
      setState("keyboard");
      end.current();
    },
  });
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  // Read when a message comes: a new render makes no new bridge, which would be a second conversation.
  const now = useRef({ mode, onMode, onDraft, locale, inside });
  useEffect(() => {
    now.current = { mode, onMode, onDraft, locale, inside };
  });

  useEffect(() => {
    const origin = new URL(opened.url).origin;
    const around = () => ({
      displayMode: now.current.mode,
      availableDisplayModes: ["inline", "fullscreen"],
      containerDimensions: { maxHeight: HEIGHT.max, ...(frame.current?.clientWidth ? { width: frame.current.clientWidth } : {}) },
      locale: now.current.locale,
      timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      platform: "web",
      userAgent: "tranibor",
    });
    let open: Waiting | null = null;
    /** One decision at a time: a page that asks for a second one is refused it. */
    const ask = (next: Waiting) => {
      open = next;
      setWaiting(next);
    };
    const settled = () => {
      open = null;
      setWaiting(null);
    };
    const talk = new InterfaceBridge({
      post: (message) => frame.current?.contentWindow?.postMessage(message, origin),
      opened,
      context: () => ({ ...lookOf(document.documentElement), ...around() }),
      onReady: () => setState("ready"),
      onHeight: setHeight,
      // Over the whole console, or in the person's box: only for a person who is in the card, never by itself.
      onMode: (next) => {
        if (next === "fullscreen" && !now.current.inside) return now.current.mode;
        now.current.onMode(next);
        return next;
      },
      onLink: (url) =>
        new Promise((settle) => {
          if (open) settle(false);
          else ask({ kind: "link", url, settle: (agreed) => (settled(), settle(agreed)), leave: () => settle(false) });
        }),
      onDraft: (text) => now.current.inside && (now.current.onDraft?.(text) ?? false),
      call: (name, args) => assistantsApi.callFromInterface(conversation, shown.id, { name, arguments: args }),
      onProposal: async (action) => {
        if (open) {
          // Nothing is left behind that the person was not asked about.
          await assistantsApi.refuseAction(conversation, action.id, "Another change was waiting").catch(() => undefined);
          return null;
        }
        const release = hold(action.id);
        try {
          return await new Promise<ConversationAction | null>((settle) =>
            ask({ kind: "write", action, settle: (done) => (settled(), settle(done)), leave: () => settle(null) }),
          );
        } finally {
          release();
          // Done, it is in the discussion's list of what was done; left undecided, among what waits there.
          void client.invalidateQueries({ queryKey: ["conversation-actions", conversation] });
        }
      },
      onClosed: () => {
        setState("stopped");
        end.current();
      },
    });
    bridge.current = talk;
    end.current = () => {
      talk.close();
      open?.leave();
      settled();
    };
    const listen = (event: MessageEvent) => {
      if (event.origin === origin && event.source !== null && event.source === frame.current?.contentWindow) talk.hear(event.data);
    };
    window.addEventListener("message", listen);
    const late = setTimeout(() => setState((was) => (was === "starting" ? "silent" : was)), START_MS);
    const look = new MutationObserver(() => talk.contextChanged(lookOf(document.documentElement)));
    look.observe(document.documentElement, { attributes: true, attributeFilter: ["data-mode"] });
    return () => {
      window.removeEventListener("message", listen);
      clearTimeout(late);
      look.disconnect();
      talk.close();
      bridge.current = null;
      open?.leave();
    };
  }, [client, conversation, opened, shown.id]);

  useEffect(() => {
    bridge.current?.contextChanged({ displayMode: mode });
  }, [mode]);

  // What waits for the person is brought above the box, which stays over the end of the thread.
  const decision = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (waiting) decision.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [waiting]);

  const missing = opened.missing_domains ?? [];
  if (ended) {
    return (
      <div role="status" className="flex flex-wrap items-center gap-3 p-3 text-sm" data-testid="interface-stopped">
        <p className="min-w-0 flex-1">{t(state === "keyboard" ? "interface.keyboard" : "interface.stopped")}</p>
        <Button size="sm" onClick={onAgain}>
          {t("interface.again")}
        </Button>
      </div>
    );
  }
  return (
    <>
      <div className={cn("relative", mode === "fullscreen" && "flex min-h-0 flex-1 flex-col")}>
        {/* Over the page until the person goes in it: a page cannot tell the console that they pressed on it. */}
        <button
          ref={cover}
          type="button"
          aria-label={t("interface.use")}
          title={t("interface.use")}
          onClick={enter}
          className={cn("absolute inset-0 z-10 w-full cursor-pointer", inside && "pointer-events-none")}
          data-testid="interface-cover"
        />
        <iframe
          ref={frame}
          src={opened.url}
          title={t("interface.of", { title: shown.title, name: shown.connector_title })}
          sandbox={SHELL_SANDBOX}
          allow={ALLOW}
          referrerPolicy="no-referrer"
          style={mode === "fullscreen" ? undefined : { height }}
          // `color-scheme` is the shell's, which says none: a browser paints a frame of another scheme on an opaque
          // white, and a card in the console's dark colours would write light on it.
          className={cn("block w-full border-0 bg-transparent [color-scheme:light]", mode === "fullscreen" && "min-h-0 flex-1")}
          data-testid="interface-frame"
        />
      </div>
      {/* Where the Tab key leaves the page, and enters it backwards: shown while it is there. */}
      <div ref={past}>
        <button type="button" onClick={() => cover.current?.focus()} className="sr-only focus:not-sr-only focus:block focus:px-3 focus:py-1.5 focus:text-xs">
          {t("interface.leave")}
        </button>
      </div>
      {state === "silent" && (
        <p role="status" className="border-t border-line p-3 text-sm text-ink-muted" data-testid="interface-silent">
          {t("interface.silent")}
        </p>
      )}
      {missing.length > 0 && (
        <p className="border-t border-line px-3 py-1.5 text-xs text-ink-muted" data-testid="interface-missing">
          {t("interface.missing", { domains: missing.join(", ") })}
        </p>
      )}
      {waiting?.kind === "link" && (
        <div ref={decision} role="group" aria-label={t("interface.link")} className="flex scroll-mb-44 flex-wrap items-center gap-2 border-t border-line p-3 text-sm" data-testid="interface-link">
          <p className="min-w-0 flex-1">
            {t("interface.link")} <span className="break-all text-ink-muted" data-verbatim>{waiting.url}</span>
          </p>
          <Button
            size="sm"
            tone="primary"
            onClick={() => {
              window.open(waiting.url, "_blank", "noopener,noreferrer");
              waiting.settle(true);
            }}
          >
            {t("interface.linkOpen")}
          </Button>
          <Button size="sm" onClick={() => waiting.settle(false)}>
            {t("interface.linkLeave")}
          </Button>
        </div>
      )}
      {waiting?.kind === "write" && (
        <div ref={decision} className="scroll-mb-44 border-t border-line p-2" data-testid="interface-write">
          <ProposalCard
            key={waiting.action.id}
            action={waiting.action}
            onConfirm={async (edits) => waiting.settle(await assistantsApi.confirmAction(conversation, waiting.action.id, edits))}
            onCancel={async (reason) => {
              await assistantsApi.refuseAction(conversation, waiting.action.id, reason);
              waiting.settle(null);
            }}
          />
        </div>
      )}
    </>
  );
}

/** The interfaces of an answer's calls, one card each. */
export function InterfaceCards({
  conversation,
  interfaces,
  onDraft,
}: {
  conversation: string;
  interfaces: readonly MessageInterface[];
  onDraft?: (text: string) => boolean;
}) {
  if (interfaces.length === 0) return null;
  return (
    <div className="space-y-3" data-testid="interface-cards">
      {interfaces.map((shown) => (
        <InterfaceCard key={shown.id} conversation={conversation} shown={shown} onDraft={onDraft} />
      ))}
    </div>
  );
}
