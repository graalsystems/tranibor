// SPDX-License-Identifier: Apache-2.0
/**
 * What an MCP server's own interface may say to the console, and what it is answered (ADR 0353). The frame, its window
 * and its origin are `interface-card.test.tsx`; the browsers' own part is `e2e-pages/interface-page.spec.ts`.
 */
import type { ConversationAction, ConversationInterfaceOpened } from "@tranibor/contracts/api";
import { describe, expect, it, vi } from "vitest";
import { HEIGHT, InterfaceBridge, LIMITS, linkOf, outcomeOf, PROTOCOL_VERSION, readMessage, type InterfaceHost } from "@/lib/interface-bridge";

const OPENED: ConversationInterfaceOpened = {
  url: "https://pages.example.net/s/t1",
  expires_at: "2026-12-22T10:05:00Z",
  tool: { name: "getIssue", title: "Get an issue", inputSchema: { type: "object" } },
  arguments: { key: "OPS-1" },
  result: { content: [{ type: "text", text: "OPS-1" }], structuredContent: { status: "To do" }, isError: false },
};
const ACTION = { id: "a1", status: "proposed", summary: "Move OPS-1" } as unknown as ConversationAction;

function talk(over: Partial<InterfaceHost> = {}) {
  const sent: Record<string, unknown>[] = [];
  const host: InterfaceHost = {
    post: (message) => void sent.push(message),
    opened: OPENED,
    context: () => ({ theme: "dark", displayMode: "inline" }),
    onHeight: vi.fn(),
    onMode: vi.fn((mode) => mode),
    onLink: vi.fn(async () => true),
    onDraft: vi.fn(() => true),
    call: vi.fn(async () => ({ result: { content: [], isError: false }, action: null })),
    onProposal: vi.fn(async () => null),
    onReady: vi.fn(),
    onClosed: vi.fn(),
    ...over,
  };
  const bridge = new InterfaceBridge(host);
  let id = 0;
  return {
    host,
    sent,
    bridge,
    tell: (method: string, params?: unknown) => bridge.hear({ jsonrpc: "2.0", method, params }),
    ask: async (method: string, params?: unknown) => {
      const mine = (id += 1);
      bridge.hear({ jsonrpc: "2.0", id: mine, method, params });
      await vi.waitFor(() => expect(sent.some((message) => message.id === mine)).toBe(true));
      return sent.find((message) => message.id === mine)! as { result?: Record<string, unknown>; error?: { code: number; message: string } };
    },
  };
}

describe("the start of an interface", () => {
  it("is answered the protocol's version, what the console does, and the call it is for", async () => {
    const { ask, sent, tell, host } = talk();
    const { result } = await ask("ui/initialize", { protocolVersion: PROTOCOL_VERSION, appCapabilities: {} });
    expect(result).toMatchObject({
      protocolVersion: "2026-01-26",
      hostInfo: { name: "tranibor" },
      hostCapabilities: { openLinks: {}, serverTools: {} },
      hostContext: { theme: "dark", toolInfo: { tool: { name: "getIssue" } } },
    });
    expect(sent.filter((message) => message.method)).toEqual([]);

    tell("ui/notifications/initialized");
    tell("ui/notifications/initialized");
    expect(sent.filter((message) => message.method)).toEqual([
      { jsonrpc: "2.0", method: "ui/notifications/tool-input", params: { arguments: { key: "OPS-1" } } },
      { jsonrpc: "2.0", method: "ui/notifications/tool-result", params: OPENED.result },
    ]);
    expect(host.onReady).toHaveBeenCalledOnce();
  });

  it("feeds nothing to a page that did not initialize, and tells it of no change", () => {
    const { tell, bridge, sent } = talk();
    tell("ui/notifications/initialized");
    bridge.contextChanged({ theme: "light" });
    expect(sent).toEqual([]);
  });

  it("does not claim what it does not do", async () => {
    const { ask } = talk();
    const { result } = await ask("ui/initialize");
    expect(Object.keys(result!.hostCapabilities as object).sort()).toEqual(["message", "openLinks", "serverTools"]);
    for (const method of ["resources/read", "ui/update-model-context", "sampling/createMessage", "tools/list", "nothing"]) {
      expect((await ask(method)).error?.code, method).toBe(-32601);
    }
    expect((await ask("ping")).result).toEqual({});
  });
});

describe("what it may ask", () => {
  it("is a height within the card's bounds", () => {
    const { tell, host } = talk();
    for (const height of [300.4, 5, 1e9]) tell("ui/notifications/size-changed", { width: 10, height });
    tell("ui/notifications/size-changed", { height: "900" });
    expect(vi.mocked(host.onHeight).mock.calls).toEqual([[300], [HEIGHT.min], [HEIGHT.max]]);
  });

  it("is a web link the person agrees to", async () => {
    const { ask, host } = talk({ onLink: vi.fn(async (url: string) => url.includes("agreed")) });
    expect((await ask("ui/open-link", { url: "https://example.com/agreed" })).result).toEqual({});
    expect((await ask("ui/open-link", { url: "https://example.com/other" })).error?.code).toBe(-32000);
    vi.mocked(host.onLink).mockClear();
    for (const url of ["javascript:alert(1)", "data:text/html,x", "/admin", "https://user:pw@example.com", 7, `https://e.com/${"x".repeat(LIMITS.linkChars)}`]) {
      expect((await ask("ui/open-link", { url })).error?.code, String(url).slice(0, 40)).toBe(-32602);
    }
    expect(host.onLink).not.toHaveBeenCalled();
    expect(linkOf("https://example.com/a b")).toBe("https://example.com/a%20b");
  });

  it("is a text in the person's box, never a message sent", async () => {
    const draft = vi.fn(() => true);
    const { ask } = talk({ onDraft: draft });
    expect((await ask("ui/message", { role: "user", content: { type: "text", text: " Assign it to me " } })).result).toEqual({});
    expect((await ask("ui/message", { role: "user", content: [{ type: "text", text: "a" }, { type: "text", text: "b" }] })).result).toEqual({});
    expect(draft.mock.calls).toEqual([["Assign it to me"], ["a\n\nb"]]);
    for (const params of [{ role: "assistant", content: { type: "text", text: "x" } }, { role: "user", content: { type: "image", data: "" } }, { role: "user", content: [] }]) {
      expect((await ask("ui/message", params)).error?.code).toBe(-32602);
    }
    draft.mockReturnValue(false);
    expect((await ask("ui/message", { role: "user", content: { type: "text", text: "x" } })).error?.code).toBe(-32000);
  });

  it("is one of the two modes, and is told the one it has", async () => {
    const { ask, host } = talk();
    expect((await ask("ui/request-display-mode", { mode: "fullscreen" })).result).toEqual({ mode: "fullscreen" });
    expect((await ask("ui/request-display-mode", { mode: "pip" })).result).toEqual({ mode: "inline" });
    expect(host.onMode).toHaveBeenCalledOnce();
  });
});

describe("a call of its server's tools", () => {
  it("gets the server's result", async () => {
    const answer = { content: [], structuredContent: { left: 3 }, isError: false };
    const { ask, host } = talk({ call: vi.fn(async () => ({ result: answer, action: null })) });
    expect((await ask("tools/call", { name: "getTransitions", arguments: { key: "OPS-1" } })).result).toEqual(answer);
    expect(host.call).toHaveBeenCalledExactlyOnceWith("getTransitions", { key: "OPS-1" });
    expect((await ask("tools/call", { arguments: {} })).error?.code).toBe(-32602);
    expect((await ask("tools/call", { name: "x", arguments: ["a"] })).error?.code).toBe(-32602);
  });

  it("waits for the person when it writes, and is told what became of it", async () => {
    const written = { ...ACTION, status: "executed", result: { status_code: 200, body: { content: [{ type: "text", text: "moved" }], isError: false } } } as unknown as ConversationAction;
    const decided = vi.fn<InterfaceHost["onProposal"]>(async () => written);
    const { ask } = talk({ call: vi.fn(async () => ({ result: null, action: ACTION })), onProposal: decided });
    expect((await ask("tools/call", { name: "transition" })).result).toEqual({ content: [{ type: "text", text: "moved" }], isError: false });
    decided.mockResolvedValueOnce(null);
    const refused = await ask("tools/call", { name: "transition" });
    expect(refused.result).toMatchObject({ isError: true });
    expect(JSON.stringify(refused.result)).toContain("nothing was written");
  });

  it("says a confirmed write that did not go through is not done", () => {
    const body = { type: "account_not_connected", connect_url: "/x" };
    expect(outcomeOf({ ...ACTION, status: "confirmed", result: { status_code: 401, body } } as unknown as ConversationAction)).toMatchObject({ isError: true });
  });

  it("is refused in the API's words", async () => {
    const { ask } = talk({ call: vi.fn(async () => Promise.reject(new Error("this interface may not call that tool"))) });
    expect((await ask("tools/call", { name: "launch" })).error).toEqual({ code: -32000, message: "this interface may not call that tool" });
  });
});

describe("a page that does not follow the rules", () => {
  it("is not heard", () => {
    const deep = Array.from({ length: 40 }).reduce<unknown>((inner) => ({ inner }), 1);
    for (const data of [null, "x", [], { method: "ping" }, { jsonrpc: "1.0", id: 1, method: "ping" }, { jsonrpc: "2.0", id: 1, method: "ping", params: { at: new Date() } }, { jsonrpc: "2.0", id: 1, method: "ping", params: { deep } }, { jsonrpc: "2.0", id: 1, method: "ping", params: { big: "x".repeat(LIMITS.messageBytes) } }]) {
      expect(readMessage(data)).toBeNull();
    }
    const { bridge, sent } = talk();
    bridge.hear({ jsonrpc: "2.0", id: { a: 1 }, method: "ping" });
    bridge.hear({ jsonrpc: "2.0", id: 1, result: {} });
    expect(sent).toEqual([]);
  });

  it("is stopped when it floods, and answered nothing after", () => {
    let at = 0;
    const { bridge, host, sent } = talk({ now: () => at });
    for (let i = 0; i < LIMITS.perMinute; i += 1) bridge.hear("noise");
    expect(host.onClosed).not.toHaveBeenCalled();
    at = 59_000;
    bridge.hear({ jsonrpc: "2.0", id: 1, method: "ping" });
    expect(host.onClosed).toHaveBeenCalledExactlyOnceWith("flood");
    at = 200_000;
    bridge.hear({ jsonrpc: "2.0", id: 2, method: "ping" });
    expect(sent).toEqual([]);
  });

  it("has a bounded number of requests waiting", async () => {
    const { bridge, sent } = talk({ call: () => new Promise(() => undefined) });
    for (let id = 1; id <= LIMITS.waiting + 1; id += 1) bridge.hear({ jsonrpc: "2.0", id, method: "tools/call", params: { name: "x" } });
    await vi.waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ id: LIMITS.waiting + 1, error: { code: -32000 } });
  });
});
