// SPDX-License-Identifier: Apache-2.0
/**
 * The console's end of the conversation with an MCP server's own interface (MCP Apps, 2026-01-26, ADR 0353): what a
 * page the server wrote may say, and what is done about it.
 *
 * **Who is heard.** `InterfaceBridge` is given the messages of one window, the shell of the frame the console made,
 * from the content host's origin only (`components/ask/interface-card.tsx`). The shell's relay adds and reads nothing.
 *
 * **What is heard.** A JSON-RPC message, a plain object of JSON values, at most `LIMITS.messageBytes`. A request this
 * file does not name is answered `-32601`; a notification it does not name is dropped. Past `LIMITS.perMinute` the
 * bridge closes: the card says it stopped, and nothing more is answered.
 *
 * **What it can do.** Be told the call it is shown for; ask for a height, within the card's bounds; ask for the full
 * window; ask to open a link, which the person agrees to; put a text in the person's own box, which they send or not;
 * call its server's tools through the API, which decides (a write comes back as a proposal the person decides, and the
 * card gets the outcome). It is told no address, no name and no token.
 */
import type { ConversationAction, ConversationInterfaceAnswer, ConversationInterfaceOpened } from "@tranibor/contracts/api";

export const PROTOCOL_VERSION = "2026-01-26";

export const LIMITS = {
  /** Messages of the interface in a rolling minute: a resize sends one for each frame. */
  perMinute: 1_200,
  /** Calls and other requests not answered yet. */
  waiting: 16,
  messageBytes: 128 * 1024,
  /** Values in one message: past it, the message is not read further. */
  values: 10_000,
  depth: 24,
  /** A text put in the person's box, and a link. */
  textChars: 8_000,
  linkChars: 4_000,
} as const;

/** The card's height in pixels, whatever the interface asks for. */
export const HEIGHT = { min: 64, max: 720, start: 240 } as const;

export type DisplayMode = "inline" | "fullscreen";
type Json = Record<string, unknown>;
type Id = string | number;

/** What the card does for the interface. */
export interface InterfaceHost {
  post: (message: Json) => void;
  opened: ConversationInterfaceOpened;
  context: () => Json;
  version?: string;
  onReady?: () => void;
  onHeight: (height: number) => void;
  /** The mode the card is in after the request. */
  onMode: (mode: DisplayMode) => DisplayMode;
  /** Resolves to whether the person agreed to open the link. */
  onLink: (url: string) => Promise<boolean>;
  /** Puts a text in the person's box; false when it already holds one. */
  onDraft: (text: string) => boolean;
  call: (name: string, args: Json) => Promise<ConversationInterfaceAnswer>;
  /** Resolves to what the person's decision gave: the write's outcome, or null when they refused it. */
  onProposal: (action: ConversationAction) => Promise<ConversationAction | null>;
  onClosed?: (why: "flood") => void;
  now?: () => number;
}

/** An object as JSON makes one. */
function isPlain(value: unknown): value is Json {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const prototype: unknown = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

function isJson(value: unknown): boolean {
  let left: number = LIMITS.values;
  const walk = (each: unknown, depth: number): boolean => {
    if ((left -= 1) < 0 || depth > LIMITS.depth) return false;
    // A key a page's script left undefined is not sent by a JSON writer: it is no value.
    if (each === undefined || each === null || typeof each === "string" || typeof each === "boolean") return true;
    if (typeof each === "number") return Number.isFinite(each);
    if (Array.isArray(each)) return each.every((item) => walk(item, depth + 1));
    return isPlain(each) && Object.values(each).every((item) => walk(item, depth + 1));
  };
  return walk(value, 0);
}

/** The message as JSON carries it, or null for anything that is not one the bridge reads. */
export function readMessage(data: unknown): Json | null {
  if (!isPlain(data) || data.jsonrpc !== "2.0" || !isJson(data)) return null;
  const text = JSON.stringify(data);
  if (new TextEncoder().encode(text).length > LIMITS.messageBytes) return null;
  return JSON.parse(text) as Json;
}

/** The link as the console opens it: an absolute web address, or null. */
export function linkOf(value: unknown): string | null {
  if (typeof value !== "string" || value.length > LIMITS.linkChars) return null;
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

/** The text of a `ui/message`: one text block, or a list of them. */
function textOf(params: Json): string | null {
  const blocks = Array.isArray(params.content) ? params.content : [params.content];
  const texts = blocks.map((block) => (isPlain(block) && block.type === "text" && typeof block.text === "string" ? block.text : null));
  if (params.role !== "user" || texts.length === 0 || texts.some((text) => text === null)) return null;
  const text = texts.join("\n\n").trim();
  return text && text.length <= LIMITS.textChars ? text : null;
}

/** What became of a write the person decided, as the result of the call that asked for it. */
export function outcomeOf(action: ConversationAction | null): Json {
  const said = (text: string, isError: boolean): Json => ({ content: [{ type: "text", text }], isError });
  if (action === null) return said("The person refused this change: nothing was written.", true);
  const body: unknown = isPlain(action.result) ? action.result.body : null;
  if (isPlain(body) && Array.isArray(body.content)) return body;
  if (action.status === "executed") return said("Done.", false);
  return said("The change was confirmed and did not go through: nothing is known to be written.", true);
}

class Refused extends Error {
  constructor(
    readonly code: number,
    message: string,
  ) {
    super(message);
  }
}
const INVALID = -32602;
const DENIED = -32000;

export class InterfaceBridge {
  private readonly now: () => number;
  private heard: number[] = [];
  private waiting = 0;
  private fed = false;
  private initialized = false;
  closed = false;

  constructor(private readonly host: InterfaceHost) {
    this.now = host.now ?? Date.now;
  }

  /** A message of the shell's window. The caller has checked which window, and from which origin. */
  hear(data: unknown): void {
    if (this.closed) return;
    const now = this.now();
    this.heard = this.heard.filter((at) => now - at < 60_000);
    this.heard.push(now);
    if (this.heard.length > LIMITS.perMinute) {
      this.close();
      this.host.onClosed?.("flood");
      return;
    }
    const message = readMessage(data);
    if (message === null || typeof message.method !== "string") return;
    const params = isPlain(message.params) ? message.params : {};
    const id = message.id;
    if (id === undefined) this.told(message.method, params);
    else if (typeof id === "string" || typeof id === "number") void this.asked(id, message.method, params);
  }

  /** Tells the interface what changed around it: the colours, the mode it is shown in. */
  contextChanged(partial: Json): void {
    if (this.initialized) this.send({ method: "ui/notifications/host-context-changed", params: partial });
  }

  close(): void {
    this.closed = true;
  }

  private send(message: Json): void {
    if (!this.closed) this.host.post({ jsonrpc: "2.0", ...message });
  }

  private told(method: string, params: Json): void {
    if (method === "ui/notifications/initialized") this.feed();
    else if (method === "ui/notifications/size-changed" && typeof params.height === "number") {
      this.host.onHeight(Math.round(Math.min(HEIGHT.max, Math.max(HEIGHT.min, params.height))));
    }
  }

  /** The arguments, then the result: once, and only after the interface said it is ready to hear them. */
  private feed(): void {
    if (this.fed || !this.initialized) return;
    this.fed = true;
    const { arguments: args, result } = this.host.opened;
    this.send({ method: "ui/notifications/tool-input", params: { arguments: args } });
    this.send({ method: "ui/notifications/tool-result", params: result });
    this.host.onReady?.();
  }

  private async asked(id: Id, method: string, params: Json): Promise<void> {
    if (this.waiting >= LIMITS.waiting) {
      this.send({ id, error: { code: DENIED, message: "too many requests are waiting for an answer" } });
      return;
    }
    this.waiting += 1;
    try {
      this.send({ id, result: await this.answer(method, params) });
    } catch (error) {
      const code = error instanceof Refused ? error.code : DENIED;
      this.send({ id, error: { code, message: error instanceof Error ? error.message : "the request failed" } });
    } finally {
      this.waiting -= 1;
    }
  }

  private async answer(method: string, params: Json): Promise<Json> {
    switch (method) {
      case "ping":
        return {};
      case "ui/initialize":
        this.initialized = true;
        return {
          protocolVersion: PROTOCOL_VERSION,
          hostInfo: { name: "tranibor", version: this.host.version ?? "1" },
          hostCapabilities: { openLinks: {}, serverTools: {}, message: { text: {} } },
          hostContext: { ...this.host.context(), toolInfo: { tool: this.host.opened.tool } },
        };
      case "ui/open-link": {
        const url = linkOf(params.url);
        if (url === null) throw new Refused(INVALID, "a link is an http or https address");
        if (!(await this.host.onLink(url))) throw new Refused(DENIED, "the person did not open the link");
        return {};
      }
      case "ui/message": {
        const text = textOf(params);
        if (text === null) throw new Refused(INVALID, "a message is a text of the person's");
        if (!this.host.onDraft(text)) throw new Refused(DENIED, "the person is not in the card, or is writing a message of their own");
        return {};
      }
      case "ui/request-display-mode": {
        const mode = params.mode === "fullscreen" || params.mode === "inline" ? params.mode : null;
        if (mode === null) return { mode: this.host.context().displayMode ?? "inline" };
        return { mode: this.host.onMode(mode) };
      }
      case "tools/call": {
        if (typeof params.name !== "string" || params.name === "") throw new Refused(INVALID, "a call names its tool");
        if (params.arguments !== undefined && !isPlain(params.arguments)) throw new Refused(INVALID, "a call's arguments are an object");
        const answered = await this.host.call(params.name, params.arguments ?? {});
        if (answered.action) return outcomeOf(await this.host.onProposal(answered.action));
        return (answered.result as Json | null | undefined) ?? outcomeOf(null);
      }
      default:
        throw new Refused(-32601, `\`${method}\` is not answered here`);
    }
  }
}

/** The console's look in the names the protocol gives an interface, read from the design system's roles. */
const VARIABLES: Record<string, string> = {
  "--color-background-primary": "--g-surface-1",
  "--color-background-secondary": "--g-surface-2",
  "--color-background-tertiary": "--g-surface-3",
  "--color-background-inverse": "--g-foreground",
  "--color-background-info": "--g-info-subtle",
  "--color-background-danger": "--g-danger-subtle",
  "--color-background-success": "--g-success-subtle",
  "--color-background-warning": "--g-warning-subtle",
  "--color-background-disabled": "--g-surface-2",
  "--color-text-primary": "--g-foreground",
  "--color-text-secondary": "--g-muted-foreground",
  "--color-text-tertiary": "--g-subtle-foreground",
  "--color-text-inverse": "--g-background",
  "--color-text-info": "--g-info-text",
  "--color-text-danger": "--g-danger-text",
  "--color-text-success": "--g-success-text",
  "--color-text-warning": "--g-warning-text",
  "--color-text-disabled": "--g-subtle-foreground",
  "--color-border-primary": "--g-border",
  "--color-border-secondary": "--g-border",
  "--color-border-tertiary": "--g-border",
  "--color-border-info": "--g-info-line",
  "--color-border-danger": "--g-danger-line",
  "--color-border-success": "--g-success-line",
  "--color-border-warning": "--g-warning-line",
  "--color-ring-primary": "--g-ring",
  "--font-sans": "--g-font-sans",
  "--font-mono": "--g-font-mono",
  "--border-radius-sm": "--g-radius-control",
  "--border-radius-md": "--g-radius-control",
  "--border-radius-lg": "--g-radius-surface",
};

/** The colours and the fonts of the console as they are now. */
export function lookOf(root: HTMLElement): Json {
  const style = getComputedStyle(root);
  const variables: Record<string, string> = {};
  for (const [theirs, ours] of Object.entries(VARIABLES)) {
    const value = style.getPropertyValue(ours).trim();
    if (value) variables[theirs] = value;
  }
  return { theme: root.dataset.mode === "light" ? "light" : "dark", styles: { variables } };
}
