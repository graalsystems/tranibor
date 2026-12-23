// SPDX-License-Identifier: Apache-2.0
import { focusManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createRef, StrictMode, useState } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Composer, type ComposerHandle } from "@/components/ask/composer";
import { LongAnswer } from "@/components/ask/step-list";
import { LEASE_MS, startOf } from "@/components/ask/use-turn";
import { ConversationView } from "@/components/assistants/conversation-view";
import { ApiError } from "@/lib/api";
import type { TurnHandlers } from "@/lib/assistants-api";
import { keepUnsent } from "@/lib/unsent";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  cancelTurn: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const wrap = (ui: React.ReactNode) => render(<QueryClientProvider client={client()}>{ui}</QueryClientProvider>);
const box = () => screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message" });
const type = (value: string) => fireEvent.change(box(), { target: { value } });
const press = (key: string, more: object = {}) => fireEvent.keyDown(box(), { key, ...more });
const place = () => screen.getByTestId("waiting-question");

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
});
afterEach(() => vi.useRealTimers());

describe("a question written during an answer (S63-174)", () => {
  function busyBox() {
    const onSend = vi.fn();
    const onStop = vi.fn();
    const ref = createRef<ComposerHandle>();
    const view = wrap(<Composer ref={ref} kept="c1" busy onSend={onSend} onStop={onStop} />);
    return { onSend, onStop, ref, view };
  }

  it("waits above the box, one at most, and is sent exactly once when the answer ends", () => {
    const { onSend, ref } = busyBox();
    type("and next month?");
    press("Enter");
    expect(box()).toHaveValue("");
    expect(place()).toHaveTextContent("Waiting: sent when the answer ends");
    expect(place()).toHaveTextContent("and next month?");
    type("a third");
    press("Enter");
    expect(box()).toHaveValue("a third");
    expect(place()).toHaveTextContent("One question is already waiting.");
    expect(onSend).not.toHaveBeenCalled();
    act(() => ref.current!.ended(true));
    act(() => ref.current!.ended(true));
    expect(onSend).toHaveBeenCalledExactlyOnceWith("and next month?");
    expect(box()).toHaveValue("a third");
    expect(place()).toBeEmptyDOMElement();
  });

  it("keeps what it names, sent at the end of the answer or recalled later (S63-175)", () => {
    const mentions = [{ kind: "work_item" as const, ref: "w1", title: "ACME-12 Export the ledger" }];
    const onSend = vi.fn();
    const ref = createRef<ComposerHandle>();
    wrap(<Composer ref={ref} busy onSend={onSend} recall={{ text: "where is @ACME-12?", mentions }} />);
    press("ArrowUp");
    expect(box()).toHaveValue("where is @ACME-12?");
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
    act(() => ref.current!.ended(true));
    expect(onSend).toHaveBeenCalledExactlyOnceWith("where is @ACME-12?", { files: [], images: [], mentions });
  });

  it("takes Research with it, and gives it back with the text", () => {
    const onSend = vi.fn();
    const ref = createRef<ComposerHandle>();
    function Box() {
      const [on, onChange] = useState(true);
      return <Composer ref={ref} busy onSend={onSend} research={{ on, onChange }} />;
    }
    wrap(<Box />);
    const chip = () => screen.queryByRole("button", { name: "Remove Research" });
    type("compare the vendors");
    press("Enter");
    expect(chip()).toBeNull();
    act(() => ref.current!.ended(true));
    expect(onSend).toHaveBeenCalledExactlyOnceWith("compare the vendors", { files: [], images: [], research: true });
    type("and in May?");
    press("Enter");
    fireEvent.click(screen.getByTestId("plus-menu"));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Research" }));
    act(() => ref.current!.ended(true));
    expect(onSend).toHaveBeenLastCalledWith("and in May?");
    type("a third");
    press("Enter");
    act(() => ref.current!.ended(false));
    expect(box()).toHaveValue("a third");
    expect(chip()).toBeInTheDocument();
  });

  it("goes back to the box, under what was typed since, when the answer did not end well", () => {
    const { onSend, ref } = busyBox();
    type("first");
    press("Enter");
    type("typed since");
    act(() => ref.current!.ended(false));
    expect(onSend).not.toHaveBeenCalled();
    expect(box()).toHaveValue("typed since\nfirst");
    expect(place()).toHaveTextContent("Not sent: it is back in the box.");
  });

  it.each(["Cancel", "Edit"])("is given back by %s without destroying what is typed", (name) => {
    const { onSend, ref } = busyBox();
    type("first");
    press("Enter");
    type("typed since");
    fireEvent.click(screen.getByRole("button", { name }));
    expect(box()).toHaveValue("typed since\nfirst");
    act(() => ref.current!.ended(true));
    expect(onSend).not.toHaveBeenCalled();
  });

  it("offers Stop alone on an empty box, and Stop with a way to wait once a text is written", () => {
    const { onStop } = busyBox();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send when the answer ends" })).not.toBeInTheDocument();
    type("more");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Send when the answer ends" }));
    expect(place()).toHaveTextContent("more");
  });

  it("comes back under the draft when the reload hydrates the server's empty box", async () => {
    keepUnsent("c1", "draft");
    keepUnsent("c1.waiting", "kept for later");
    const ui = (
      <QueryClientProvider client={client()}>
        <Composer kept="c1" onSend={vi.fn()} />
      </QueryClientProvider>
    );
    const node = document.body.appendChild(document.createElement("div"));
    node.innerHTML = renderToString(ui);
    const root = await act(async () => hydrateRoot(node, ui));
    expect(box()).toHaveValue("draft\nkept for later");
    act(() => root.unmount());
    node.remove();
  });

  it("comes back as a draft after the page was left, and never sends itself", () => {
    const { view } = busyBox();
    type("kept for later");
    press("Enter");
    view.unmount();
    const onSend = vi.fn();
    const ref = createRef<ComposerHandle>();
    render(
      <StrictMode>
        <QueryClientProvider client={client()}>
          <Composer ref={ref} kept="c1" onSend={onSend} />
        </QueryClientProvider>
      </StrictMode>,
    );
    expect(box()).toHaveValue("kept for later");
    expect(place()).toBeEmptyDOMElement();
    act(() => ref.current!.ended(true));
    expect(onSend).not.toHaveBeenCalled();
  });
});

describe("the up arrow (S63-174)", () => {
  const recalling = () => wrap(<Composer onSend={vi.fn()} recall={{ text: "what changed?" }} />);

  it.each(["ArrowDown", "Escape"])("recalls the last question in an empty box, which %s empties again", (key) => {
    recalling();
    press("ArrowUp");
    expect(box()).toHaveValue("what changed?");
    expect(box().selectionStart).toBe("what changed?".length);
    press(key);
    expect(box()).toHaveValue("");
  });

  it("leaves a written text, a composition and a changed recall alone", () => {
    recalling();
    press("ArrowUp", { isComposing: true });
    expect(box()).toHaveValue("");
    type("mine");
    press("ArrowUp");
    expect(box()).toHaveValue("mine");
    type("");
    press("ArrowUp");
    type("what changed? since May");
    press("Escape");
    expect(box()).toHaveValue("what changed? since May");
  });

  it("does nothing without a history", () => {
    wrap(<Composer onSend={vi.fn()} />);
    press("ArrowUp");
    expect(box()).toHaveValue("");
  });
});

describe("in a discussion (S63-174)", () => {
  const head = { id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 1, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
  const before = [
    { role: "user", content: "Why did rates move?" },
    { role: "assistant", content: "They rose.", response: 1, at: "2026-11-10T08:01:00Z" },
  ];
  const answered = [...before, { role: "user", content: "and?" }, { role: "assistant", content: "Then fell.", response: 2, at: "2026-11-10T08:02:00Z" }];

  /** The first turn is held open until `finish`, which says how it went and what the conversation then holds. */
  function discussion(lease: string | null = null) {
    let held: { handlers: TurnHandlers; resolve: () => void; reject: (cause: unknown) => void } | null = null;
    const hold = (handlers: TurnHandlers, signal?: AbortSignal) =>
      new Promise<void>((resolve, reject) => {
        held = { handlers, resolve, reject };
        signal?.addEventListener("abort", () => reject(new DOMException("stopped", "AbortError")));
      });
    mocks.conversation.mockResolvedValue({ ...head, messages: before, turn_lease_until: lease });
    mocks.conversationActions.mockResolvedValue({ items: [] });
    mocks.myAssistants.mockResolvedValue({ items: [] });
    mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
    mocks.cancelTurn.mockResolvedValue({});
    mocks.streamTurn.mockResolvedValue(undefined);
    mocks.streamTurn.mockImplementationOnce((_id, _text, handlers, signal) => hold(handlers, signal));
    mocks.followTurn.mockImplementation((_id, handlers, signal) => hold(handlers, signal));
    render(
      <StrictMode>
        <QueryClientProvider client={client()}>
          <ConversationView id="c1" />
        </QueryClientProvider>
      </StrictMode>,
    );
    return async (messages: object[], how: (handlers: TurnHandlers) => void = (h) => h.onDone({ status: "completed" })) => {
      mocks.conversation.mockResolvedValue({ ...head, messages, turn_lease_until: null });
      await act(async () => {
        how(held!.handlers);
        held!.resolve();
      });
    };
  }

  async function askThenQueue() {
    await screen.findByText("They rose.");
    type("and?");
    press("Enter");
    await screen.findByRole("button", { name: "Stop" });
    type("and after that?");
    press("Enter");
    expect(place()).toHaveTextContent("and after that?");
  }

  const sent = () => mocks.streamTurn.mock.calls.map((call) => call[1]);

  it("sends the waiting question once, after the answer", async () => {
    const finish = discussion();
    await askThenQueue();
    await finish(answered);
    await waitFor(() => expect(sent()).toEqual(["and?", "and after that?"]));
    expect(box()).toHaveValue("");
  });

  it("sends it although the conversation was read again, still held, during the answer", async () => {
    const finish = discussion();
    await askThenQueue();
    // Coming back to the window reads the discussion again while the turn holds it.
    mocks.conversation.mockResolvedValue({ ...head, messages: before, turn_lease_until: new Date(Date.now() + LEASE_MS).toISOString() });
    const reads = mocks.conversation.mock.calls.length;
    await act(async () => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
    });
    await waitFor(() => expect(mocks.conversation.mock.calls.length).toBeGreaterThan(reads));
    await finish(answered);
    focusManager.setFocused(undefined);
    await waitFor(() => expect(sent()).toEqual(["and?", "and after that?"]));
  });

  async function givenBack(finish: () => Promise<void>, calls = ["and?"]) {
    await finish();
    await waitFor(() => expect(box()).toHaveValue("and after that?"));
    expect(place()).toHaveTextContent("Not sent: it is back in the box.");
    expect(sent()).toEqual(calls);
  }

  it("gives it back when the answer failed", async () => {
    const finish = discussion();
    await askThenQueue();
    // Even when an answer is stored: what the stream says wins.
    await givenBack(() => finish(answered, (h) => h.onDone({ status: "failed", error: { code: "model_error" } })));
  });

  it("gives it back when the budget is spent", async () => {
    const finish = discussion();
    await askThenQueue();
    await givenBack(() => finish(answered, (h) => h.onError("spent", "budget_exceeded", "conversation")));
  });

  it("gives it back when the person stopped the answer", async () => {
    const finish = discussion();
    await askThenQueue();
    // The answer may land as the person stops it.
    await givenBack(() => finish(answered, () => fireEvent.click(screen.getByRole("button", { name: "Stop" }))));
  });

  it("gives it back when the stream closed and left no answer", async () => {
    const finish = discussion();
    await askThenQueue();
    await givenBack(() => finish(before, () => {}));
  });

  it("gives it back when the answer waits for a decision", async () => {
    const finish = discussion();
    await askThenQueue();
    const last = { ...answered.at(-1), decisions: [{ request: "r1", work_item: "w1" }] };
    await givenBack(() => finish([...answered.slice(0, -1), last]));
  });

  it("gives it back when the answer proposes a change to confirm", async () => {
    const finish = discussion();
    await askThenQueue();
    mocks.conversationActions.mockResolvedValue({
      items: [{ id: "a1", status: "proposed", created_at: "2026-11-10T08:01:30Z", need: "n", operation: "o", arguments: {}, summary: "Change it", conversation_id: "c1", kind: "write" }],
    });
    await givenBack(() => finish(answered));
  });

  it("sends it when the page was opened while an answer ran", async () => {
    const finish = discussion(new Date(Date.now() + LEASE_MS - 5_000).toISOString());
    await screen.findByRole("button", { name: "Stop" });
    type("and after that?");
    press("Enter");
    mocks.streamTurn.mockReset().mockResolvedValue(undefined);
    await finish(answered);
    await waitFor(() => expect(sent()).toEqual(["and after that?"]));
  });

  it("follows on when the other replica's answer is polled", async () => {
    discussion(new Date(Date.now() + LEASE_MS).toISOString());
    mocks.followTurn.mockRejectedValue(new ApiError(409, { title: "elsewhere" }));
    await waitFor(() => expect(mocks.followTurn).toHaveBeenCalled());
    expect(sent()).toEqual([]);
  });

  it("recalls the person's last question", async () => {
    discussion();
    await screen.findByText("They rose.");
    press("ArrowUp");
    expect(box()).toHaveValue("Why did rates move?");
  });
});

describe("a long answer (S63-174)", () => {
  it("shows its time from 10 s, silent, and says once from 20 s that the page may be left", () => {
    vi.useFakeTimers();
    render(<LongAnswer since={Date.now()} />);
    act(() => vi.advanceTimersByTime(9_000));
    expect(screen.queryByTestId("long-answer")).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(1_000));
    expect(screen.getByText("10 s")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByText(/You can leave/)).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(62_000));
    expect(screen.getByTestId("long-answer")).toHaveTextContent("1 min 12 s");
    expect(screen.getAllByText("You can leave this page: the answer continues.")).toHaveLength(1);
  });

  it("starts from the question's time or the lease, so a reload does not start at 0", () => {
    const now = Date.parse("2026-11-10T08:10:00Z");
    const lease = new Date(now - 42_000 + LEASE_MS).toISOString();
    expect(startOf({ turn_lease_until: lease, messages: [] } as never, now)).toBe(now - 42_000);
    const asked = { turn_lease_until: lease, messages: [{ role: "user", content: "q", at: "2026-11-10T08:09:00Z" }] };
    expect(startOf(asked as never, now)).toBe(now - 60_000);
    expect(startOf(undefined, now)).toBeNull();
  });
});
