// SPDX-License-Identifier: Apache-2.0
/**
 * The card a service draws of a call, in the discussion (ADR 0353): when it is asked for, how it is framed, whom the
 * console hears, and what the person decides outside the frame.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ConversationAction } from "@tranibor/contracts/api";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InterfaceCards } from "@/components/ask/interface-card";
import { ApiError } from "@/lib/api";
import { useHeldActions } from "@/lib/interface-held";
import { ALLOW } from "@/lib/pages";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));
const mocks = vi.hoisted(() => ({ openInterface: vi.fn(), callFromInterface: vi.fn(), confirmAction: vi.fn(), refuseAction: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const ORIGIN = "https://pages.example.net";
const SHOWN = { id: "i1", connector: "jira", connector_title: "Jira", operation: "getIssue", title: "Get an issue" };
const OPENED = { url: `${ORIGIN}/s/t1`, expires_at: "2026-12-22T10:05:00Z", tool: { name: "getIssue" }, arguments: { key: "OPS-1" }, result: { content: [] }, missing_domains: [], open_domains: [], border: true };
const ACTION = { id: "a1", kind: "write", need: "jira", operation: "transition", status: "proposed", summary: "Move OPS-1 to Done", arguments: { to: "Done" }, created_at: "2026-12-22T10:00:00Z", target: { source: "jira", interface: "i1" } } as unknown as ConversationAction;

const Held = () => <output data-testid="held">{[...useHeldActions()].join()}</output>;
function view(onDraft?: (text: string) => boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <InterfaceCards conversation="c1" interfaces={[SHOWN]} onDraft={onDraft} />
      <Held />
    </QueryClientProvider>,
  );
}
const frame = async () => (await screen.findByTestId("interface-frame")) as HTMLIFrameElement;

/** What the shell's window posts, and what the console posted back to it. */
async function shell() {
  const element = await frame();
  const post = vi.spyOn(element.contentWindow!, "postMessage").mockImplementation(() => undefined);
  const say = (data: unknown, from: Partial<MessageEventInit> = {}) =>
    act(async () => void window.dispatchEvent(new MessageEvent("message", { data, origin: ORIGIN, source: element.contentWindow, ...from })));
  const answers = () => post.mock.calls.map(([message]) => message as { id?: number; method?: string; result?: unknown; error?: unknown });
  return { element, post, say, answers, to: (id: number) => answers().find((each) => each.id === id) };
}
const request = (id: number, method: string, params: unknown = {}) => ({ jsonrpc: "2.0", id, method, params });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.openInterface.mockResolvedValue(OPENED);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("the card of a service", () => {
  it("frames the content host's shell and denies it every feature", async () => {
    view();
    const element = await frame();
    expect(mocks.openInterface).toHaveBeenCalledExactlyOnceWith("c1", "i1");
    expect(element).toHaveAttribute("src", `${ORIGIN}/s/t1`);
    expect(element.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin allow-forms");
    expect(element.getAttribute("allow")).toBe(ALLOW);
    expect(element.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(screen.getByRole("region", { name: "Get an issue, shown by Jira" })).toBeInTheDocument();
  });

  it("is asked for only once it comes into view", async () => {
    let seen: (entries: { isIntersecting: boolean }[]) => void = () => undefined;
    vi.stubGlobal("IntersectionObserver", class { constructor(tell: typeof seen) { seen = tell; } observe() {} disconnect() {} });
    view();
    act(() => seen([{ isIntersecting: false }]));
    expect(mocks.openInterface).not.toHaveBeenCalled();
    act(() => seen([{ isIntersecting: true }]));
    await frame();
  });

  it("hears its own frame, from the content host's origin, and no one else", async () => {
    view();
    const { say, post, to } = await shell();
    await say(request(1, "ping"), { source: window });
    await say(request(2, "ping"), { origin: "https://elsewhere.example" });
    await say(request(3, "ping"), { origin: "null" });
    expect(post).not.toHaveBeenCalled();
    await say(request(4, "ping"));
    await waitFor(() => expect(to(4)).toMatchObject({ result: {} }));
    expect(post.mock.calls[0]![1]).toBe(ORIGIN);
  });

  it("keeps its frame while it is folded or widened, and Escape brings it back", async () => {
    view();
    const { element, say, answers } = await shell();
    await say(request(1, "ui/initialize"));
    await say({ jsonrpc: "2.0", method: "ui/notifications/size-changed", params: { height: 333 } });
    expect(element.style.height).toBe("333px");
    fireEvent.click(screen.getByRole("button", { name: "Show in the full window" }));
    expect(screen.getByTestId("interface-card").className).toContain("fixed");
    await waitFor(() => expect(answers()).toContainEqual(expect.objectContaining({ method: "ui/notifications/host-context-changed", params: { displayMode: "fullscreen" } })));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByTestId("interface-card").className).not.toContain("fixed");
    fireEvent.click(screen.getByRole("button", { name: /Jira · Get an issue/ }));
    expect(element).not.toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /Jira · Get an issue/ }));
    expect(await frame()).toBe(element);
    expect(mocks.openInterface).toHaveBeenCalledOnce();
  });

  it("tells the card of the console's colours when they change", async () => {
    const root = document.documentElement;
    try {
      root.dataset.mode = "dark";
      view();
      const { say, answers, to } = await shell();
      await say(request(1, "ui/initialize"));
      await waitFor(() => expect(to(1)).toMatchObject({ result: { hostContext: { theme: "dark", displayMode: "inline", locale: "en" } } }));
      root.dataset.mode = "light";
      await waitFor(() => expect(answers()).toContainEqual(expect.objectContaining({ method: "ui/notifications/host-context-changed", params: expect.objectContaining({ theme: "light" }) })));
    } finally {
      delete root.dataset.mode;
    }
  });

  it("opens a link only when the person agrees, on the address they are shown", async () => {
    const open = vi.fn();
    vi.stubGlobal("open", open);
    view();
    const { say, to } = await shell();
    await say(request(1, "ui/open-link", { url: "https://jira.example.com/OPS-1" }));
    const asked = screen.getByTestId("interface-link");
    expect(asked).toHaveTextContent("https://jira.example.com/OPS-1");
    await say(request(2, "ui/open-link", { url: "https://jira.example.com/other" }));
    await waitFor(() => expect(to(2)).toHaveProperty("error"));
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(within(asked).getByRole("button", { name: "Open" }));
    expect(open).toHaveBeenCalledExactlyOnceWith("https://jira.example.com/OPS-1", "_blank", "noopener,noreferrer");
    await waitFor(() => expect(to(1)).toHaveProperty("result"));
    await say(request(3, "ui/open-link", { url: "https://jira.example.com/OPS-2" }));
    fireEvent.click(screen.getByRole("button", { name: "Do not open" }));
    await waitFor(() => expect(to(3)).toHaveProperty("error"));
    expect(open).toHaveBeenCalledOnce();
  });

  it("asks the person about a write in the console's own words, and gives the card the outcome", async () => {
    const body = { content: [{ type: "text", text: "moved" }], isError: false };
    mocks.callFromInterface.mockResolvedValue({ result: null, action: ACTION });
    mocks.confirmAction.mockResolvedValue({ ...ACTION, status: "executed", result: { status_code: 200, body } });
    view();
    const { say, to } = await shell();
    await say(request(1, "tools/call", { name: "transition", arguments: { to: "Done" } }));
    const asked = await screen.findByTestId("interface-write");
    expect(asked).toHaveTextContent("Move OPS-1 to Done");
    expect(screen.getByTestId("held")).toHaveTextContent("a1");
    expect(to(1)).toBeUndefined();
    fireEvent.click(within(asked).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(to(1)).toMatchObject({ result: body }));
    expect(mocks.confirmAction).toHaveBeenCalledExactlyOnceWith("c1", "a1", undefined);
    expect(screen.queryByTestId("interface-write")).toBeNull();
    await waitFor(() => expect(screen.getByTestId("held")).toBeEmptyDOMElement());
  });

  it("refuses a second write while one waits, on the server too", async () => {
    mocks.callFromInterface.mockResolvedValueOnce({ result: null, action: ACTION }).mockResolvedValueOnce({ result: null, action: { ...ACTION, id: "a2" } });
    mocks.refuseAction.mockResolvedValue({});
    view();
    const { say, to } = await shell();
    await say(request(1, "tools/call", { name: "transition" }));
    await screen.findByTestId("interface-write");
    await say(request(2, "tools/call", { name: "transition" }));
    await waitFor(() => expect(to(2)).toMatchObject({ result: { isError: true } }));
    expect(mocks.refuseAction).toHaveBeenCalledExactlyOnceWith("c1", "a2", expect.any(String));
    expect(to(1)).toBeUndefined();
  });

  it("covers the console and puts a message in the person's box only once they went in it", async () => {
    const onDraft = vi.fn(() => true);
    view(onDraft);
    const { say, to } = await shell();
    const message = { role: "user", content: { type: "text", text: "Assign it to me" } };
    await say(request(1, "ui/message", message));
    await say(request(2, "ui/request-display-mode", { mode: "fullscreen" }));
    await waitFor(() => expect(to(2)).toMatchObject({ result: { mode: "inline" } }));
    expect(to(1)).toHaveProperty("error");
    expect(onDraft).not.toHaveBeenCalled();
    expect(screen.getByTestId("interface-card").className).not.toContain("fixed");
    fireEvent.click(screen.getByRole("button", { name: "Use the card" }));
    await say(request(3, "ui/message", message));
    expect(onDraft).toHaveBeenCalledExactlyOnceWith("Assign it to me");
    await say(request(4, "ui/request-display-mode", { mode: "fullscreen" }));
    await waitFor(() => expect(to(4)).toMatchObject({ result: { mode: "fullscreen" } }));
    expect(screen.getByTestId("interface-card").className).toContain("fixed");
    await say(request(5, "ui/request-display-mode", { mode: "inline" }));
    expect(screen.getByTestId("interface-card").className).not.toContain("fixed");
  });

  it("names the addresses nobody approved", async () => {
    mocks.openInterface.mockResolvedValue({ ...OPENED, missing_domains: ["https://cdn.example.com"] });
    view();
    expect(await screen.findByTestId("interface-missing")).toHaveTextContent("https://cdn.example.com");
  });

  it("says why it cannot be shown, offers the account to connect, and opens again when asked", async () => {
    const problem = { title: "The interface", status: 502, code: "interface_unreadable", connect_url: "/account/connected-accounts/jira" };
    mocks.openInterface.mockRejectedValueOnce(new ApiError(502, problem as never));
    view();
    const refused = await screen.findByTestId("interface-refused");
    expect(refused).toHaveTextContent("The service did not give its card.");
    expect(within(refused).getByRole("link", { name: "Connect Jira" })).toHaveAttribute("href", "/account/connected-accounts/jira");
    fireEvent.click(within(refused).getByRole("button", { name: "Try again" }));
    await frame();
  });

  it("says when it has not started, and stops one that floods", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    view();
    const { say } = await shell();
    act(() => void vi.advanceTimersByTime(20_001));
    expect(screen.getByTestId("interface-silent")).toBeInTheDocument();
    await say(request(1, "ui/initialize"));
    await say({ jsonrpc: "2.0", method: "ui/notifications/initialized" });
    expect(screen.queryByTestId("interface-silent")).toBeNull();
    act(() => {
      const source = (screen.getByTestId("interface-frame") as HTMLIFrameElement).contentWindow;
      for (let i = 0; i < 1_201; i += 1) window.dispatchEvent(new MessageEvent("message", { data: "noise", origin: ORIGIN, source }));
    });
    expect(screen.getByTestId("interface-stopped")).toBeInTheDocument();
    expect(screen.queryByTestId("interface-frame")).toBeNull();
  });

  it("has the keyboard only while the person is in it, and is stopped the third time it takes it", async () => {
    mocks.callFromInterface.mockResolvedValue({ result: null, action: ACTION });
    view();
    const { element, say } = await shell();
    const box = document.body.appendChild(document.createElement("textarea"));
    /** A page that takes the focus, and the moment the console needs to see it. */
    const takes = () =>
      act(async () => {
        element.focus();
        await new Promise((done) => setTimeout(done, 5));
      });
    try {
      const cover = screen.getByRole("button", { name: "Use the card" });
      act(() => box.focus());
      await takes();
      expect(document.activeElement).toBe(box);
      fireEvent.pointerDown(cover);
      fireEvent.click(cover);
      await takes();
      expect(document.activeElement, "the person went in it").toBe(element);
      expect(cover.className).toContain("pointer-events-none");
      act(() => box.focus());
      expect(cover.className).not.toContain("pointer-events-none");
      await say(request(1, "tools/call", { name: "transition" }));
      await screen.findByTestId("interface-write");
      expect(screen.getByTestId("held")).toHaveTextContent("a1");
      await takes();
      await takes();
      expect(screen.getByTestId("interface-stopped")).toHaveTextContent("kept taking the keyboard");
      expect(element).not.toBeInTheDocument();
      expect(document.activeElement).toBe(box);
      // What it was waiting for is not lost with it: the discussion lists it among what waits for the person.
      await waitFor(() => expect(screen.getByTestId("held")).toBeEmptyDOMElement());
      expect(mocks.refuseAction).not.toHaveBeenCalled();
    } finally {
      box.remove();
    }
  });
});
