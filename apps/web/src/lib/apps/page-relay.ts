// SPDX-License-Identifier: Apache-2.0
/**
 * The relay between a partner's page and the app's shell (ADR 0391 point 6, S112-41), as the console's relay of
 * records is (`lib/records-relay.ts`): the one thing the shell hears from a page.
 *
 * **One request, from the frame it made, once.** `/libs/app-<version>.js` posts one request for a channel to the
 * shell's window. It is answered only when `event.source` is the page framed by the shell of the frame made here,
 * and only once per frame, then the listener is gone. A second request, or one after the page navigated, is not
 * answered. The page is hostile by assumption.
 *
 * **Five messages, checked before anything is asked.** `block`, `file`, `decide`, `start`, `open`: a plain object of
 * known keys, a block of THIS screen, an item and a file that were given on this channel, a screen the role opens,
 * JSON of at most `LIMITS.messageBytes`, without transferred ports. `LIMITS.refusals` refused messages, more than
 * `LIMITS.waiting` waiting or more than `LIMITS.perMinute` in a minute close the channel.
 *
 * **It decides nothing.** `decide` and `start` go to the host, which opens the platform's sheet (`confirm-sheet.tsx`)
 * or refuses. They do not hold the queue: the page reads while the person reads.
 */
import type { AppBlock } from "@tranibor/contracts/api";
import { useEffect, useRef, type RefObject } from "react";
import { ApiError } from "@/lib/api";

export const PROTOCOL = "app";
export const PROTOCOL_VERSION = 1;
export const KINDS = ["block", "file", "decide", "start", "open"] as const;
export type Kind = (typeof KINDS)[number];

export const LIMITS = {
  waiting: 8,
  perMinute: 120,
  settleMs: 25,
  messageBytes: 20 * 1024,
  refusals: 10,
  values: 200,
  /** `open` in a minute, over every frame of this tab: two pages cannot send each other the person for ever. */
  opensPerMinute: 10,
} as const;

/** A screen's, a block's and a choice's id, as `app.schema.json` writes them; a work item's and a file's. */
const NAME = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const ID = /^[A-Za-z0-9_-]{1,64}$/;
const MAX_ID = 2 ** 31 - 1;

export type Values = Record<string, string | number | boolean>;
export type Relayed =
  | { id: number; kind: "block"; block: string; cursor?: string }
  | { id: number; kind: "file"; item: string; file: string }
  | { id: number; kind: "decide"; block: string; item: string; choice: string; values: Values }
  | { id: number; kind: "start"; block: string; values: Values }
  | { id: number; kind: "open"; screen: string };

/** What this channel may name: the screen's blocks, the role's screens, and the items it was given. */
export type Known = {
  blocks: ReadonlySet<string>;
  screens: ReadonlySet<string>;
  /** item → block it was given by → the ids of the files of its card there */
  items: Map<string, Map<string, Set<string>>>;
};

export type Refusal =
  | "malformed"
  | "unknown_kind"
  | "unknown_block"
  | "unknown_item"
  | "unknown_screen"
  | "too_large"
  | "ports";
export type Checked = { ok: true; message: Relayed } | { ok: false; id: number | null; code: Refusal; reason: string };

const KEYS: Record<Kind, { required: readonly string[]; optional: readonly string[] }> = {
  block: { required: ["id", "kind", "block"], optional: ["cursor"] },
  file: { required: ["id", "kind", "item", "file"], optional: [] },
  decide: { required: ["id", "kind", "block", "item", "choice"], optional: ["values"] },
  start: { required: ["id", "kind", "block"], optional: ["values"] },
  open: { required: ["id", "kind", "screen"], optional: [] },
};

function isPlain(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const prototype: unknown = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

const matches = (pattern: RegExp, value: unknown): value is string => typeof value === "string" && pattern.test(value);

/** A form's values: a flat object of texts, numbers and yes or no. */
function isValues(value: unknown): value is Values {
  if (!isPlain(value)) return false;
  const entries = Object.entries(value);
  return (
    entries.length <= LIMITS.values &&
    entries.every(
      ([name, each]) =>
        name !== "__proto__" && (typeof each === "string" || typeof each === "boolean" || Number.isFinite(each)),
    )
  );
}

export function isChannelRequest(data: unknown): boolean {
  return isPlain(data) && data.tranibor === PROTOCOL && data.ask === "channel";
}

/** Checks one message of the port against what this channel may name. */
export function checked(data: unknown, ports: readonly MessagePort[], known: Known): Checked {
  const refuse = (code: Refusal, reason: string, id: number | null = null): Checked => ({ ok: false, id, code, reason });
  if (!isPlain(data)) return refuse("malformed", "a message is an object");
  const raw = data.id;
  const id = typeof raw === "number" && Number.isSafeInteger(raw) && raw >= 1 && raw <= MAX_ID ? raw : null;
  if (ports.length > 0) return refuse("ports", "a message transfers nothing", id);
  if (id === null) return refuse("malformed", "a message has an `id`, a whole number from 1");
  const kind = data.kind;
  if (typeof kind !== "string" || !(KINDS as readonly string[]).includes(kind)) {
    return refuse("unknown_kind", `a message is one of ${KINDS.join(", ")}`, id);
  }
  const keys = KEYS[kind as Kind];
  const names = [...keys.required, ...keys.optional];
  if (Object.keys(data).some((key) => !names.includes(key)) || keys.required.some((key) => !(key in data))) {
    return refuse("malformed", `\`${kind}\` takes ${names.join(", ")}`, id);
  }
  if (data.values !== undefined && !isValues(data.values)) {
    return refuse("malformed", "values are texts, numbers and yes or no, by field", id);
  }
  // Only texts, numbers and the flat object above are left: it can be written down.
  let size: number;
  try {
    size = new TextEncoder().encode(JSON.stringify(data)).length;
  } catch {
    return refuse("malformed", "a message holds JSON values only", id);
  }
  if (size > LIMITS.messageBytes) {
    return refuse("too_large", `a message is at most ${LIMITS.messageBytes / 1024} KiB as JSON`, id);
  }
  const { block, item } = data;
  if (keys.required.includes("block") && !(matches(NAME, block) && known.blocks.has(block))) {
    return refuse("unknown_block", "this screen has no such block", id);
  }
  if (keys.required.includes("item")) {
    const given = matches(ID, item) ? known.items.get(item) : undefined;
    if (!given || (kind === "decide" && !given.has(block as string))) {
      return refuse("unknown_item", "this item was not given to this page", id);
    }
    if (kind === "file" && !(matches(ID, data.file) && [...given.values()].some((files) => files.has(data.file as string)))) {
      return refuse("unknown_item", "this file was not given to this page", id);
    }
  }
  const values = { ...((data.values ?? {}) as Values) };
  switch (kind) {
    case "block": {
      const cursor = data.cursor;
      if (cursor !== undefined && (typeof cursor !== "string" || cursor.length > 512)) {
        return refuse("malformed", "a cursor is the text a block gave", id);
      }
      return { ok: true, message: { id, kind, block: block as string, cursor } };
    }
    case "file":
      return { ok: true, message: { id, kind, item: item as string, file: data.file as string } };
    case "decide":
      if (!matches(NAME, data.choice)) return refuse("malformed", "a choice is named by its id", id);
      return { ok: true, message: { id, kind, block: block as string, item: item as string, choice: data.choice, values } };
    case "start":
      return { ok: true, message: { id, kind, block: block as string, values } };
    default: {
      const screen = data.screen;
      if (!matches(NAME, screen) || !known.screens.has(screen)) return refuse("unknown_screen", "no such screen", id);
      return { ok: true, message: { id, kind: "open", screen } };
    }
  }
}

/** Why the shell did not do what the page asked: its code and a sentence, told to the page. */
export class PageRefusal extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

/** What the shell does with a checked message. A refusal is thrown, as a `PageRefusal` or the API's error. */
export type PageHost = {
  block: (block: string, cursor?: string) => Promise<AppBlock>;
  file: (item: string, block: string, file: string) => Promise<Blob>;
  decide: (block: string, item: string, choice: string, values: Values) => Promise<unknown>;
  start: (block: string, values: Values) => Promise<unknown>;
  open: (screen: string) => void;
};

function failure(error: unknown): { code: string; message: string } {
  if (error instanceof PageRefusal) return { code: error.code, message: error.message };
  if (error instanceof ApiError) {
    const code = (error.problem as { code?: unknown }).code;
    return { code: typeof code === "string" ? code : "failed", message: error.message };
  }
  return { code: "failed", message: "the app could not be reached" };
}

/** The `open` of the last minute, over every frame. */
let opened: number[] = [];
export function forgetOpens(): void {
  opened = [];
}

/** The shell's end of one page's channel. */
export class AppRelay {
  private waiting: Relayed[] = [];
  private busy = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private heard: number[] = [];
  private refused = 0;
  closed: string | null = null;

  constructor(
    private readonly port: MessagePort,
    private readonly known: Known,
    private readonly host: () => PageHost,
    private readonly onClosed?: (why: string) => void,
    private readonly now: () => number = Date.now,
  ) {
    port.onmessage = (event: MessageEvent) => this.hear(event.data, event.ports);
    port.onmessageerror = () => this.hear(undefined, []);
  }

  private hear(data: unknown, ports: readonly MessagePort[]): void {
    if (this.closed !== null) return;
    const now = this.now();
    this.heard = this.heard.filter((at) => now - at < 60_000);
    this.heard.push(now);
    if (this.heard.length > LIMITS.perMinute || this.waiting.length + (this.busy ? 1 : 0) >= LIMITS.waiting) {
      this.close("flood");
      return;
    }
    const message = checked(data, ports, this.known);
    if (!message.ok) {
      this.answer({ id: message.id, ok: false, error: { code: message.code, message: message.reason } });
      if ((this.refused += 1) >= LIMITS.refusals) this.close("refused");
      return;
    }
    this.waiting.push(message.message);
    if (this.timer === null && !this.busy) this.timer = setTimeout(() => void this.drain(), LIMITS.settleMs);
  }

  private async drain(): Promise<void> {
    this.timer = null;
    while (this.closed === null && this.waiting.length > 0) {
      const message = this.waiting.shift()!;
      // A gesture waits for a person: the page goes on reading meanwhile.
      if (message.kind === "decide" || message.kind === "start") {
        void this.perform(message);
        continue;
      }
      this.busy = true;
      await this.perform(message);
      this.busy = false;
    }
  }

  private async perform(message: Relayed): Promise<void> {
    try {
      this.answer({ id: message.id, ok: true, value: await this.relayed(message) });
    } catch (error) {
      this.answer({ id: message.id, ok: false, error: failure(error) });
    }
  }

  private async relayed(message: Relayed): Promise<unknown> {
    const host = this.host();
    switch (message.kind) {
      case "block": {
        const block = await host.block(message.block, message.cursor);
        for (const card of block.cards ?? []) {
          const given = this.known.items.get(card.item) ?? new Map<string, Set<string>>();
          given.set(message.block, new Set([...(card.documents ?? []), ...(card.photos ?? [])].map((file) => file.id)));
          this.known.items.set(card.item, given);
        }
        return block;
      }
      case "file": {
        const [block] = [...this.known.items.get(message.item)!].find(([, files]) => files.has(message.file))!;
        return host.file(message.item, block, message.file);
      }
      case "decide":
        return host.decide(message.block, message.item, message.choice, message.values);
      case "start":
        return host.start(message.block, message.values);
      case "open": {
        const now = this.now();
        opened = opened.filter((at) => now - at < 60_000);
        if (opened.length >= LIMITS.opensPerMinute) throw new PageRefusal("too_many", "too many screens were asked for");
        opened.push(now);
        host.open(message.screen);
        return null;
      }
    }
  }

  private answer(said: Record<string, unknown>): void {
    if (this.closed === null) this.port.postMessage(said);
  }

  /** Tells the page that what it read may have changed. */
  changed(): void {
    this.answer({ changed: true });
  }

  close(why: string): void {
    if (this.closed !== null) return;
    this.port.postMessage({ closed: why });
    this.closed = why;
    this.waiting = [];
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    this.port.onmessage = null;
    this.port.close();
    if (why !== "gone") this.onClosed?.(why);
  }
}

/**
 * A press of the person themselves, not one a script made. A function of its own so that a test, which can make no
 * trusted event, can stand in for it.
 */
export function realPress(event: { nativeEvent: Event }): boolean {
  return event.nativeEvent.isTrusted;
}

/** The page framed by the shell of `frame`: the shell holds one frame, the page's. */
function pageOf(frame: HTMLIFrameElement | null): Window | null {
  const shell = frame?.contentWindow;
  return shell && shell.length > 0 ? shell[0]! : null;
}

const answered = new WeakSet<object>();

/** What the page is told when its channel opens. */
export type Hello = {
  language: string;
  mode: string;
  colour: string | null;
  screen: string;
  features: readonly string[];
  currency: string;
  time_zone: string;
};

/**
 * Answers the one request for a channel of the page framed in `frame`, while `address` is the frame's. Returns the
 * channel's relay, to tell it of a change.
 */
export function usePageChannel({
  frame,
  address,
  hello,
  blocks,
  screens,
  host,
  onAsked,
  onClosed,
}: {
  frame: RefObject<HTMLIFrameElement | null>;
  address: string | null;
  hello: Hello;
  blocks: readonly string[];
  screens: readonly string[];
  host: PageHost;
  /** The page asked for its channel. */
  onAsked: () => void;
  onClosed: (why: string) => void;
}): RefObject<AppRelay | null> {
  const said = useRef({ hello, blocks, screens, host, onAsked, onClosed });
  useEffect(() => {
    said.current = { hello, blocks, screens, host, onAsked, onClosed };
  });
  const relay = useRef<AppRelay | null>(null);
  useEffect(() => {
    if (address === null) return;
    const listener = (event: MessageEvent) => {
      const page = pageOf(frame.current);
      if (page === null || event.source !== page || answered.has(page) || !isChannelRequest(event.data)) return;
      answered.add(page);
      window.removeEventListener("message", listener);
      const now = said.current;
      const channel = new MessageChannel();
      const known: Known = { blocks: new Set(now.blocks), screens: new Set(now.screens), items: new Map() };
      relay.current = new AppRelay(
        channel.port1,
        known,
        () => said.current.host,
        (why) => said.current.onClosed(why),
      );
      // An opaque origin cannot be named: the answer goes to the window that asked, which is the page's.
      page.postMessage(
        { tranibor: PROTOCOL, answer: "channel", version: PROTOCOL_VERSION, available: true, ...now.hello },
        "*",
        [channel.port2],
      );
      now.onAsked();
    };
    window.addEventListener("message", listener);
    return () => {
      window.removeEventListener("message", listener);
      relay.current?.close("gone");
      relay.current = null;
    };
  }, [address, frame]);
  return relay;
}
