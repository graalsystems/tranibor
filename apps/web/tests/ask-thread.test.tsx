// SPDX-License-Identifier: Apache-2.0
import { LOCALE_KEY } from "@/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useImperativeHandle, type Ref } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { Composer, composerMaxPx, type ComposerAssistHandle, type ComposerBox } from "@/components/ask/composer";
import { ConversationView } from "@/components/assistants/conversation-view";
import { api, ApiError } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  cancelTurn: vi.fn(),
  conversationFeedback: vi.fn(),
  confirmAction: vi.fn(),
  refuseAction: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const summary = { id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 2, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
const source = { n: 1, kind: "document", title: "Rate policy", version: "3", url: "https://docs.example.com/rate-policy", read_at: "2026-11-10T08:01:00Z" };
const said = {
  ...summary,
  messages: [
    { role: "user", content: "Why did rates move?" },
    { role: "assistant", content: "Rates rose [1].", steps: [{ id: "s1", kind: "knowledge", label: "Searched the rate policy", state: "done" }], sources: [source], response: 1 },
  ],
};

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
});

afterEach(() => vi.useRealTimers());

describe("the Composer", () => {
  it("sends nothing when Enter is pressed while an answer is on its way: the question waits", () => {
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} busy />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "next one" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(box).toHaveValue("");
    expect(screen.getByTestId("waiting-question")).toHaveTextContent("next one");
  });

  it("gives an assist the text, the cursor, a way to rewrite a range, and the keys first", () => {
    const onSend = vi.fn();
    function Assist({ text, caret, replaceRange, ref }: ComposerBox & { ref: Ref<ComposerAssistHandle> }) {
      useImperativeHandle(ref, () => ({
        onKeyDown: (event) => {
          if (event.key !== "Enter" || !text.slice(0, caret).endsWith("@al")) return false;
          replaceRange(caret - 3, caret, "Alpha ");
          return true;
        },
      }));
      return <output>{`${caret}:${text}`}</output>;
    }
    wrap(<Composer onSend={onSend} assist={Assist} />);
    const box = screen.getByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "see @al now" } });
    box.setSelectionRange(7, 7);
    fireEvent.select(box);
    expect(screen.getByRole("status")).toHaveTextContent("7:see @al now");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box).toHaveValue("see Alpha  now");
    expect(box.selectionStart).toBe(10);
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("see Alpha  now");
  });

  it("sends on Enter, keeps Shift+Enter for a new line, and sends nothing empty", () => {
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "hello" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledExactlyOnceWith("hello");
    expect(box).toHaveValue("");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("shows Stop instead of Send while a turn runs, and sends nothing on Enter then", () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    wrap(<Composer onSend={onSend} onStop={onStop} busy />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "next" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledOnce();
  });
});

describe("the thread", () => {
  it("names the [n] source link in French when the locale is French", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<AskThread id="c1" conversation={said as never} />);
      expect(screen.getByRole("link", { name: "Source n° 1" })).toHaveAttribute("href", "#m1-source-1");
      expect(screen.queryByRole("link", { name: "Source 1" })).not.toBeInTheDocument();
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });

  it("shows the steps and the numbered sources of an answer, with [n] pointing at its source", () => {
    wrap(<AskThread id="c1" conversation={said as never} />);
    expect(screen.getByLabelText("What I did")).toHaveTextContent("Searched the rate policy");
    expect(screen.getByRole("link", { name: "Source 1" })).toHaveAttribute("href", "#m1-source-1");
    const list = screen.getByLabelText("Sources");
    expect(within(list).getByRole("link", { name: "Rate policy" })).toHaveAttribute("href", "https://docs.example.com/rate-policy");
    expect(list.querySelector("#m1-source-1")).not.toBeNull();
  });

  it("does not link a source whose address is not safe", () => {
    const unsafe = { ...said, messages: [said.messages[0], { ...said.messages[1], sources: [{ ...source, url: "javascript:alert(1)" }] }] };
    wrap(<AskThread id="c1" conversation={unsafe as never} />);
    expect(within(screen.getByLabelText("Sources")).queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("Rate policy")).toBeInTheDocument();
  });

  it("links an https address in the answer that is not a source, and only a safe one", () => {
    const body = "See [the docs](https://elsewhere.example/p) and [bad](javascript:alert(1)) and [http](http://x.example)";
    const linked = { ...said, messages: [said.messages[0], { ...said.messages[1], content: body }] };
    wrap(<AskThread id="c1" conversation={linked as never} />);
    expect(screen.getByRole("link", { name: "the docs" })).toHaveAttribute("href", "https://elsewhere.example/p");
    expect(screen.getByRole("link", { name: "the docs" })).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
    expect(screen.queryByRole("link", { name: "http" })).toBeNull();
  });

  it("shows the steps and sources as they stream, then the stored ones", async () => {
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onStep!({ id: "s1", kind: "search", label: "Searching your projects", state: "started" });
      h.onStep!({ id: "s1", kind: "search", label: "Searching your projects", state: "done" });
      h.onSource!(source);
      h.onDelta!("Rates rose [1]");
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "why?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText("Searching your projects")).toBeInTheDocument();
    expect(screen.getAllByLabelText("done")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Source 1" })).toHaveAttribute("href", "#live-source-1");
    expect(mocks.streamTurn.mock.calls[0]![0]).toBe("c1");
    await act(async () => finish());
  });

  it("drops what streamed before a tool was called, which is the model's working", async () => {
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onDelta!("The routes themselves must be in app.py.");
      h.onStep!({ id: "s1", kind: "read", label: "Reading app.py", state: "started" });
      h.onDelta!("It is in app.py.");
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "where?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText("It is in app.py.")).toBeInTheDocument();
    expect(screen.queryByText(/routes themselves/)).toBeNull();
    await act(async () => finish());
  });

  it("puts a thumb on every answer, naming each by its number", async () => {
    const two = { ...said, messages: [...said.messages, { role: "user", content: "And then?" }, { role: "assistant", content: "Flat.", response: 2 }] };
    mocks.conversationFeedback.mockResolvedValue({});
    wrap(<AskThread id="c1" conversation={two as never} />);
    expect(screen.getAllByRole("button", { name: "Good answer" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "Bad answer" })).toHaveLength(2);
    fireEvent.click(screen.getAllByRole("button", { name: "Good answer" })[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenCalledWith("c1", { rating: "up", comment: null, response: 1 }));
    expect(await screen.findByText("Thank you for your feedback.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Good answer" })).toHaveLength(1);
  });

  it("copies an answer", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    wrap(<AskThread id="c1" conversation={said as never} />);
    fireEvent.click(within(screen.getByTestId("answer")).getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("Rates rose [1].");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("copies a question, without the note about its files (S63-135)", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const asked = { ...said, messages: [{ role: "user", content: "Read this\n\n[Files attached to this message. a.md]" }] };
    wrap(<AskThread id="c1" conversation={asked as never} />);
    fireEvent.click(within(screen.getByTestId("question")).getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("Read this");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it.each([
    ["refused", { writeText: () => Promise.reject(new Error("NotAllowedError")) }],
    ["absent", undefined],
  ])("says when the clipboard is %s (S63-135)", async (_, clipboard) => {
    Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true });
    wrap(<AskThread id="c1" conversation={said as never} />);
    fireEvent.click(within(screen.getByTestId("answer")).getByRole("button", { name: "Copy" }));
    expect(await screen.findByRole("button", { name: "Could not copy: select the text instead" })).toBeInTheDocument();
  });

  it("shows what an answer cost behind its details button, and no button when the turn left no record (S63-87)", () => {
    const usage = { model: "tranibor-standard", provider_model: "claude-sonnet", input_tokens: 32913, output_tokens: 896, tool_calls: 4, cost_usd: 0.11, duration_s: 18.4 };
    const costed = { ...said, messages: [said.messages[0], { ...said.messages[1], usage }] };
    const { unmount } = wrap(<AskThread id="c1" conversation={costed as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    const details = screen.getByTestId("answer-details");
    expect(details).toHaveTextContent("Claude Sonnet");
    expect(details).not.toHaveTextContent("cache");
    expect(screen.queryByTestId("answer-context")).not.toBeInTheDocument();
    expect(details).toHaveTextContent("32,913");
    expect(details).toHaveTextContent("896");
    expect(details).toHaveTextContent("Tools called4");
    expect(details).toHaveTextContent("$0.11");
    expect(details).toHaveTextContent("18.4 s");
    unmount();
    wrap(<AskThread id="c1" conversation={said as never} />);
    expect(screen.queryByRole("button", { name: "Details of this answer" })).not.toBeInTheDocument();
  });

  it("shows the details button once the server has counted the turn, without a reload (S63-144)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const usage = { model: "tranibor-standard", provider_model: "claude-sonnet", input_tokens: 10, output_tokens: 2, tool_calls: 0, cost_usd: 0.01, duration_s: 1 };
    const at = new Date().toISOString();
    const early = { ...said, messages: [said.messages[0], { ...said.messages[1], at }] };
    const counted = { ...said, messages: [said.messages[0], { ...said.messages[1], at, usage }] };
    mocks.conversation.mockResolvedValueOnce(early).mockResolvedValueOnce(early).mockResolvedValue(counted);
    wrap(<ConversationView id="c1" />);
    await screen.findByText(/Rates rose/);
    expect(screen.queryByRole("button", { name: "Details of this answer" })).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(7000));
    expect(await screen.findByRole("button", { name: "Details of this answer" })).toBeInTheDocument();
    const reads = mocks.conversation.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(20_000));
    expect(mocks.conversation).toHaveBeenCalledTimes(reads);
  });

  it("does not ask again for the details of an old answer that left no record (S63-144)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.conversation.mockResolvedValue({ ...said, messages: [said.messages[0], { ...said.messages[1], at: "2026-11-10T08:01:00Z" }] });
    wrap(<ConversationView id="c1" />);
    await screen.findByText(/Rates rose/);
    await act(() => vi.advanceTimersByTimeAsync(20_000));
    expect(mocks.conversation).toHaveBeenCalledTimes(1);
  });

  it("says an answer came from the person's own AI account, and no money for it (S89-97)", () => {
    const usage = { model: "platform/claude-opus", provider_model: "claude-opus-5-5", input_tokens: 1200, output_tokens: 30, tool_calls: 1, cost_usd: null, credential: "subscription", duration_s: 4 };
    const mine = { ...said, messages: [said.messages[0], { ...said.messages[1], usage }] };
    const { unmount } = wrap(<AskThread id="c1" conversation={mine as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    expect(screen.getByTestId("answer-details")).toHaveTextContent("Answered onyour own AI account");
    expect(screen.getByTestId("answer-details")).not.toHaveTextContent("Cost");
    unmount();
    const paid = { ...said, messages: [said.messages[0], { ...said.messages[1], usage: { ...usage, credential: null } }] };
    wrap(<AskThread id="c1" conversation={paid as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    expect(screen.getByTestId("answer-details")).not.toHaveTextContent("Answered on");
    expect(screen.getByTestId("answer-details")).toHaveTextContent("Costunknown");
  });

  it("splits the tokens in by what the cache served, and shows what filled the context (S63-140)", () => {
    const sections = { system: 1650, "tools.platform": 7175, "tools.mcp": 67217, skills: 0, knowledge: 0, memory: 0, messages: 33492, backend: 0 };
    const usage = {
      model: "platform/claude-opus", provider_model: "anthropic/claude-opus-5-5", input_tokens: 443665, cache_read_tokens: 334307,
      cache_write_tokens: 109346, output_tokens: 1132, model_calls: 6, tool_calls: 8, cost_usd: 0.6363, duration_s: 36.8,
      context: { call: 8, at: "2026-12-13T12:14:22Z", model: "platform/claude-opus", prompt_tokens: 109534, max_input_tokens: 1000000, source: "loop", sections },
    };
    const costed = { ...said, messages: [said.messages[0], { ...said.messages[1], usage }] };
    wrap(<AskThread id="c1" conversation={costed as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    const details = screen.getByTestId("answer-details");
    expect(details).toHaveTextContent("Claude Opus 5.5");
    expect(details).toHaveTextContent("Calls6");
    expect(details).toHaveTextContent("read from the cache334,307");
    expect(details).toHaveTextContent("written to the cache109,346");
    expect(details).toHaveTextContent("not cached12");
    const context = screen.getByTestId("answer-context");
    expect(context).toHaveTextContent("109,534 / 1,000,000 (11.0%)");
    expect(context).toHaveTextContent("MCP tools67,2176.7%");
    expect(context).toHaveTextContent("Free space890,46689.0%");
    expect(context).not.toHaveTextContent("Skills");
  });

  it("says what a turn cost when it produced nothing, in both languages (S63-161)", () => {
    const usage = { model: "tranibor-standard", provider_model: "claude-sonnet", input_tokens: 439795, output_tokens: 51460, tool_calls: 3, cost_usd: 0.69, without_result: true, duration_s: 90 };
    const empty = { ...said, messages: [said.messages[0], { ...said.messages[1], usage }] };
    const view = wrap(<AskThread id="c1" conversation={empty as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    expect(screen.getByTestId("answer-without-result")).toHaveTextContent("This attempt cost $0.69 and produced nothing.");
    view.unmount();
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      const french = wrap(<AskThread id="c1" conversation={empty as never} />);
      fireEvent.click(screen.getByRole("button", { name: "Détails de cette réponse" })); // lang: fr-ok
      expect(screen.getByTestId("answer-without-result")).toHaveTextContent("Cette tentative a coûté"); // lang: fr-ok
      french.unmount();
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
    // An answer that gave a result says nothing of the sort.
    const fine = { ...said, messages: [said.messages[0], { ...said.messages[1], usage: { ...usage, without_result: false } }] };
    wrap(<AskThread id="c2" conversation={fine as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Details of this answer" }));
    expect(screen.queryByTestId("answer-without-result")).toBeNull();
  });

  it("tells a failed turn's cost beside its reason (S63-161)", async () => {
    mocks.streamTurn.mockImplementation(async (_i: string, _t: string, h: Record<string, (x: unknown) => void>) =>
      h.onDone!({ status: "failed", error: { code: "output_cut", message: "cut" }, turn_usage: { without_result: true, cost_usd: 0.69 } }),
    );
    wrap(<AskThread id="c1" conversation={said as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("This attempt cost $0.69 and produced nothing.", { exact: false })).toBeInTheDocument();
  });

  it("says an answer's details in French when the locale is French (S63-87)", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      const usage = { model: "tranibor-standard", provider_model: null, input_tokens: 1200, output_tokens: 30, tool_calls: 1, cost_usd: null, duration_s: null };
      const costed = { ...said, messages: [said.messages[0], { ...said.messages[1], usage }] };
      wrap(<AskThread id="c1" conversation={costed as never} />);
      fireEvent.click(screen.getByRole("button", { name: "Détails de cette réponse" })); // lang: fr-ok
      const details = screen.getByTestId("answer-details");
      expect(details).toHaveTextContent("tranibor-standard");
      expect(details).toHaveTextContent("Jetons en entrée");
      expect(details).toHaveTextContent("inconnu");
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });

  it("retries the last answer by replacing the last exchange, and hides the replaced one meanwhile", async () => {
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async () => {
      await new Promise<void>((resolve) => (finish = resolve));
    });
    wrap(<AskThread id="c1" conversation={said as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "Why did rates move?", expect.anything(), expect.anything(), { replaceLast: true, detach: true });
    expect(screen.queryByText("Rates rose", { exact: false })).not.toBeInTheDocument();
    expect(screen.getAllByText("Why did rates move?")).toHaveLength(1);
    await act(async () => finish());
  });

  it("reads \"Your discussions about this\" again once a turn has run (S63-96)", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const spy = vi.spyOn(client, "invalidateQueries");
    render(
      <QueryClientProvider client={client}>
        <AskThread id="c1" conversation={said as never} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["discussions-about"] }));
  });

  it("edits only the last message of the person, and sends the edit as a replacement", async () => {
    const two = { ...said, messages: [...said.messages, { role: "user", content: "And then?" }, { role: "assistant", content: "Flat.", response: 2 }] };
    mocks.streamTurn.mockResolvedValue(undefined);
    wrap(<AskThread id="c1" conversation={two as never} />);
    expect(screen.getAllByRole("button", { name: "Edit" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getAllByLabelText("Message")[0]!;
    expect(box).toHaveValue("And then?");
    fireEvent.change(box, { target: { value: "And after that?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "And after that?", expect.anything(), expect.anything(), { replaceLast: true, detach: true });
  });

  it("edits and tries again the person's words, without the note about the files and without naming files", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    const asked = { ...said, messages: [{ role: "user", content: "Read this\n\n[Files attached to this message. a.md]" }, said.messages[1]] };
    wrap(<AskThread id="c1" conversation={asked as never} />);
    const sent = ["c1", "Read this", expect.anything(), expect.anything(), { replaceLast: true, detach: true }];
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn.mock.calls[0]).toEqual(sent);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getAllByLabelText("Message")[0]).toHaveValue("Read this");
    fireEvent.click(screen.getByRole("button", { name: "Send again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(2));
    expect(mocks.streamTurn.mock.calls[1]).toEqual(sent);
  });

  it("marks \"Your discussions about this\" to be read again once a turn has run", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["discussions-about", "work_item:w1"], { items: [] });
    render(
      <QueryClientProvider client={client}>
        <AskThread id="c1" conversation={said as never} />
      </QueryClientProvider>,
    );
    expect(client.getQueryState(["discussions-about", "work_item:w1"])?.isInvalidated).toBe(false);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "And then?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(client.getQueryState(["discussions-about", "work_item:w1"])?.isInvalidated).toBe(true));
  });

  it("stops a running turn: aborts the stream and cancels it on the server, with no error shown", async () => {
    mocks.cancelTurn.mockResolvedValue(summary);
    mocks.streamTurn.mockImplementation(
      (_i: string, _t: string, _h: unknown, signal: AbortSignal) =>
        new Promise((_ok, reject) => signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))),
    );
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() => expect(mocks.cancelTurn).toHaveBeenCalledWith("c1"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("a turn that was stopped before its answer (found in production, 2026-12-21)", () => {
  const stopped = {
    ...summary,
    title: "Why did rates move?",
    messages: [
      { role: "user", content: "Why did rates move?" },
      {
        role: "note",
        content: "Turn 1 was stopped before its answer.",
        phrase: { key: "note.stopped", params: { turn: "1" } },
        steps: [{ id: "s1", kind: "read", label: "Read the rate policy", state: "done" }],
      },
    ],
  };

  it("keeps the question, says the turn stopped, shows what it did, and tries again in its place", async () => {
    mocks.streamTurn.mockReturnValue(new Promise(() => undefined));
    wrap(<AskThread id="c1" conversation={stopped as never} />);
    expect(screen.getByText("Why did rates move?")).toBeInTheDocument();
    const note = screen.getByTestId("stopped-turn");
    expect(note).toHaveTextContent("Stopped before the answer.");
    expect(within(note).getByText("Read the rate policy", { exact: false })).toBeInTheDocument();
    fireEvent.click(within(note).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "Why did rates move?", expect.anything(), expect.anything(), { replaceLast: true, detach: true });
  });

  it("offers no Try again on a stopped turn that a later exchange answered", () => {
    const later = { ...stopped, messages: [...stopped.messages, { role: "user", content: "And now?" }, { role: "assistant", content: "Now." }] };
    wrap(<AskThread id="c1" conversation={later as never} />);
    expect(within(screen.getByTestId("stopped-turn")).queryByRole("button")).toBeNull();
  });
});

describe("a turn the person walks away from (ADR 0154 §4)", () => {
  it("is not cancelled when the discussion's page goes away, and is followed again when the person comes back", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    let signal: AbortSignal | undefined;
    mocks.streamTurn.mockImplementation((_id: string, _text: string, _handlers: unknown, given: AbortSignal) => {
      signal = given;
      return new Promise(() => undefined);
    });
    const page = wrap(<ConversationView id="c1" />);
    await screen.findByLabelText("Message");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Write the tool" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ detach: true });
    page.unmount(); // another discussion opened: the stream closes, the turn runs on, nothing asks it to stop
    expect(signal?.aborted).toBe(true);
    expect(mocks.cancelTurn).not.toHaveBeenCalled();

    const held = { ...summary, turn_lease_until: new Date(Date.now() + 60_000).toISOString(), messages: [] };
    mocks.conversation.mockResolvedValue(held);
    mocks.followTurn.mockReturnValue(new Promise(() => undefined));
    wrap(<ConversationView id="c1" />);
    await waitFor(() => expect(mocks.followTurn).toHaveBeenCalledTimes(1));
    expect(mocks.followTurn.mock.calls[0]![0]).toBe("c1");
  });
});

describe("a turn this page did not start", () => {
  it("is followed when the server lets us", async () => {
    mocks.conversation.mockResolvedValue({ ...said, turn_lease_until: new Date(Date.now() + 60_000).toISOString() });
    mocks.followTurn.mockResolvedValue(undefined);
    wrap(<ConversationView id="c1" />);
    await waitFor(() => expect(mocks.followTurn).toHaveBeenCalledTimes(1));
    expect(mocks.followTurn.mock.calls[0]![0]).toBe("c1");
  });

  it("is read again every 2 s while the conversation says it is held, when /events answers 409, and its steps come from the messages", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const until = new Date(Date.now() + 60_000).toISOString();
    const held = { ...summary, turn_lease_until: until, messages: [{ role: "user", content: "Why?" }] };
    const settled = { ...said, turn_lease_until: null };
    mocks.followTurn.mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "runs on another replica" }));
    // the first read opens the page; the polls follow
    mocks.conversation.mockResolvedValueOnce(held).mockResolvedValueOnce(held).mockResolvedValueOnce(held).mockResolvedValue(settled);
    wrap(<ConversationView id="c1" />);
    await waitFor(() => expect(mocks.followTurn).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(mocks.conversation).toHaveBeenCalledTimes(2));
    expect(screen.getByText("An answer is on its way…")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1900);
    });
    expect(mocks.conversation).toHaveBeenCalledTimes(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    expect(mocks.conversation).toHaveBeenCalledTimes(3);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(await screen.findByLabelText("What I did")).toHaveTextContent("Searched the rate policy");
    expect(screen.queryByText("An answer is on its way…")).not.toBeInTheDocument();
    const calls = mocks.conversation.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(mocks.conversation.mock.calls.length, "the polling stopped once the hold was over").toBe(calls);
  });
});

describe("what the person reads", () => {
  it("says a proposal in plain words, nothing changing before Confirm", async () => {
    mocks.conversation.mockResolvedValue({ ...said, org: "northwind" });
    mocks.conversationActions.mockResolvedValue({
      items: [{ id: "a1", conversation_id: "c1", kind: "write", need: "orders", operation: "place_order", arguments: { isin: "FR001" }, summary: "Buy 10 units of FR001", status: "proposed", created_at: "2026-11-10T08:00:00Z" }],
    });
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Buy 10 units of FR001")).toBeInTheDocument();
    expect(screen.getByText("Needs your OK")).toBeInTheDocument();
    expect(screen.getByText("Nothing changes until you confirm.")).toBeInTheDocument();
  });
});

describe("the Composer grows and sticks", () => {
  function sized(height: number) {
    Object.defineProperty(HTMLTextAreaElement.prototype, "scrollHeight", { configurable: true, get: () => height });
  }
  afterEach(() => {
    delete (HTMLTextAreaElement.prototype as unknown as Record<string, unknown>).scrollHeight;
  });

  it("grows to what is written, up to its maximum, then scrolls inside", () => {
    sized(130);
    wrap(<Composer onSend={vi.fn()} />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "a\nb\nc" } });
    expect(box.style.height).toBe("130px");
    expect(box.style.overflowY).toBe("hidden");
    sized(900);
    fireEvent.change(box, { target: { value: "x".repeat(2000) } });
    // S63-91: about 40 % of the window (jsdom's is 768 px high), no longer a fixed 240 px.
    expect(composerMaxPx()).toBe(307);
    expect(box.style.height).toBe("307px");
    expect(box.style.overflowY).toBe("auto");
  });

  it("is sticky at the bottom in the thread, and not when editing", () => {
    wrap(<AskThread id="c1" conversation={said as never} />);
    expect(screen.getAllByTestId("composer")[0]!.className).toContain("sticky");
    wrap(<Composer onSend={vi.fn()} />);
    expect(screen.getAllByTestId("composer").at(-1)!.className).not.toContain("sticky");
  });
});

describe("the end of the thread", () => {
  function scrolling() {
    const box = document.createElement("div");
    box.style.overflowY = "auto";
    document.body.appendChild(box);
    let top = 0;
    Object.defineProperty(box, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(box, "clientHeight", { configurable: true, value: 400 });
    Object.defineProperty(box, "scrollTop", { configurable: true, get: () => top, set: (v: number) => (top = v) });
    return { box, top: () => top, set: (v: number) => (top = v) };
  }
  const streaming = () => {
    let push: (chunk: string) => void = () => undefined;
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      push = h.onDelta!;
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    return { push: (c: string) => act(async () => push(c)), finish: () => act(async () => finish()) };
  };

  it("follows the text while the person is at the end, and stops once they scroll up", async () => {
    const view = scrolling();
    const stream = streaming();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />
      </QueryClientProvider>,
      { container: view.box },
    );
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "why?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await stream.push("Rates");
    expect(view.top(), "scrolled to the end").toBe(1000);
    // the person scrolls up to read: nothing moves under them
    view.set(100);
    fireEvent.scroll(view.box);
    await stream.push(" rose and rose");
    expect(view.top()).toBe(100);
    // back near the end: following again
    view.set(560);
    fireEvent.scroll(view.box);
    await stream.push(" again");
    expect(view.top()).toBe(1000);
    await stream.finish();
  });

  it("on the page, scrolls to the bottom of the thread, its box, and not to the footer under it (S63-91)", async () => {
    // The page scrolls (no scrolling box around the thread): the document is 2000 px tall, a footer under the
    // thread, whose bottom is at 1200 px in a 900 px window. The end shows the thread's bottom at the window's
    // bottom (1200 - 900 = 300), so the box sits on the window's edge; 2000 would lift it above the footer.
    const scrollTo = vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
    const height = vi.spyOn(document.documentElement, "scrollHeight", "get").mockReturnValue(2000);
    const inner = window.innerHeight;
    window.innerHeight = 900;
    let scrolled = 0;
    Object.defineProperty(window, "scrollY", { configurable: true, get: () => scrolled });
    const rect = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function (this: Element) {
      return this.getAttribute("data-testid") === "ask-thread" ? ({ bottom: 1200 - scrolled } as DOMRect) : rect.call(this);
    };
    try {
      wrap(<AskThread id="c1" conversation={said as never} />);
      await waitFor(() => expect(scrollTo).toHaveBeenCalled());
      expect(scrollTo).toHaveBeenLastCalledWith({ top: 300 });
      expect(scrollTo).not.toHaveBeenCalledWith({ top: 2000 });
      // Scrolled there, the person is at the end: no "go to the latest" button.
      scrolled = 300;
      fireEvent.scroll(window);
      expect(screen.queryByRole("button", { name: "Go to the latest message" })).toBeNull();
    } finally {
      Element.prototype.getBoundingClientRect = rect;
      window.innerHeight = inner;
      delete (window as unknown as Record<string, unknown>).scrollY;
      height.mockRestore();
      scrollTo.mockRestore();
    }
  });
});

describe("what a settled answer says of its work", () => {
  const three = [
    { id: "a", kind: "search", label: "Searched your projects", state: "done" },
    { id: "b", kind: "knowledge", label: "Read the rate policy", state: "done" },
    { id: "c", kind: "knowledge", label: "Read the pricing note", state: "done" },
  ];

  it("folds the steps into one line after the answer, and opens on the list", () => {
    const folded = { ...said, messages: [said.messages[0], { ...said.messages[1], steps: three }] };
    wrap(<AskThread id="c1" conversation={folded as never} />);
    const summary = screen.getByText("Read 3 things");
    const details = summary.closest("details")!;
    expect(details).not.toHaveAttribute("open");
    expect(within(details).getByLabelText("What I did")).toHaveTextContent("Read the pricing note");
    fireEvent.click(summary);
    expect(details).toHaveAttribute("open");
  });

  it("says one thing in the singular", () => {
    wrap(<AskThread id="c1" conversation={said as never} />);
    expect(screen.getByText("Read 1 thing")).toBeInTheDocument();
  });

  it("keeps the whole list open while the turn runs", async () => {
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onStep!(three[0]);
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "why?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText("Searched your projects")).toBeInTheDocument();
    expect(screen.queryByTestId("steps-summary")).not.toBeInTheDocument();
    await act(async () => finish());
  });

  it("says what was searched, from the reach the server counted, live and from the history", async () => {
    const reach = { projects: 3, work_items: 1, bases: 5, web_pages: 0 };
    wrap(<AskThread id="c1" conversation={{ ...said, messages: [said.messages[0], { ...said.messages[1], reach }] } as never} />);
    expect(screen.getByTestId("reach-line")).toHaveTextContent("Searched: 3 projects, 1 ticket, 5 knowledge bases");

    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      h.onDelta!("Done");
      h.onDone!({ status: "completed", reach: { projects: 1, work_items: 0, bases: 0, web_pages: 2 } });
      await new Promise<void>(() => undefined);
    });
    wrap(<AskThread id="c2" conversation={{ ...summary, messages: [] } as never} />);
    const box = screen.getAllByLabelText("Message").at(-1)!;
    fireEvent.change(box, { target: { value: "why?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(screen.getAllByTestId("reach-line").at(-1)).toHaveTextContent("Searched: 1 project, 2 web pages"));
  });

  it("shows no coverage line when nothing was read", () => {
    wrap(<AskThread id="c1" conversation={{ ...said, messages: [said.messages[0], { ...said.messages[1], reach: { projects: 0, work_items: 0, bases: 0, web_pages: 0 } }] } as never} />);
    expect(screen.queryByTestId("reach-line")).not.toBeInTheDocument();
  });
});

describe("a proposal in plain words", () => {
  it("shows what would change as label and value rows, never as JSON", async () => {
    mocks.conversation.mockResolvedValue({ ...said, org: "northwind" });
    mocks.conversationActions.mockResolvedValue({
      items: [
        {
          id: "a1", conversation_id: "c1", kind: "write", need: "orders", operation: "place_order",
          arguments: { project_slug: "alpha", unit_price: 12 },
          diff: { status: { from: "open", to: "closed" }, notify: true, labels: ["a", "b"], owner: null },
          summary: "Close the order", status: "proposed", created_at: "2026-11-10T08:00:00Z",
        },
      ],
    });
    wrap(<ConversationView id="c1" />);
    const diff = await screen.findByTestId("action-diff");
    expect(diff).toHaveAttribute("aria-label", "What would change");
    expect(diff.tagName).toBe("DL");
    expect(diff).toHaveTextContent("Status from");
    expect(diff).toHaveTextContent("open");
    expect(diff).toHaveTextContent("Notify");
    expect(diff).toHaveTextContent("yes");
    expect(diff).toHaveTextContent("a, b");
    expect(diff).toHaveTextContent("Owner");
    expect(diff.textContent).not.toMatch(/[{}"[\]]/);
    expect(screen.getByText("Project")).toBeInTheDocument();
    expect(screen.queryByText(/slug/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/project slug/i)).not.toBeInTheDocument();
    expect(diff.closest("pre")).toBeNull();
  });
});

describe("a draft left in the discussion (S63-64)", () => {
  it("shows the request an answer drafted for under the answer, labelled to review", async () => {
    const waiting = {
      id: "w1",
      tracker_key: "REC-12",
      pending_request: {
        id: "r1",
        kind: "approval",
        requested_at: "2026-11-10T08:00:00Z",
        draft: { kind: "approve", summary: "Approve: all green", note: "Green [1].", by: "lea@acme.dev", via: { door: "ask" }, at: "2026-11-10T08:02:00Z" },
      },
    };
    const item = vi.spyOn(api, "workItem").mockResolvedValue(waiting as never);
    const conversation = { ...said, messages: [said.messages[0]!, { ...said.messages[1]!, decisions: [{ work_item: "w1", request: "r1" }] }] };
    wrap(<AskThread id="c1" conversation={conversation as never} />);
    expect(await screen.findByTestId("decision-inline-label")).toHaveTextContent("To review");
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    item.mockRestore();
  });

  it("shows one decision bar for a request several answers name, under the latest answer", async () => {
    const waiting = { id: "w1", tracker_key: "REC-12", pending_request: { id: "r1", kind: "approval", requested_at: "2026-11-10T08:00:00Z" } };
    const item = vi.spyOn(api, "workItem").mockResolvedValue(waiting as never);
    const again = { request: "r1", work_item: "w1" };
    const conversation = {
      ...said,
      messages: [
        said.messages[0]!,
        { ...said.messages[1]!, decisions: [again] },
        { role: "user", content: "Still waiting?" },
        { role: "assistant", content: "Yes, it still waits.", decisions: [again] },
      ],
    };
    wrap(<AskThread id="c1" conversation={conversation as never} />);
    expect(await screen.findAllByTestId("decision-inline")).toHaveLength(1);
    const answers = screen.getAllByText(/./, { selector: "p" });
    expect(answers.length).toBeGreaterThan(0);
    // the bar sits in the card of the LAST answer
    const cards = screen.getAllByTestId("decision-inline")[0]!.closest("[class*='space-y-2']")!.parentElement!;
    expect(cards.textContent).toContain("Yes, it still waits.");
    item.mockRestore();
  });

  it("shows no decision bar for an answer that drafted nothing", () => {
    wrap(<AskThread id="c1" conversation={said as never} />);
    expect(screen.queryByTestId("decision-inline")).toBeNull();
  });

  it("offers Prepare my answer for a waiting request and sends it through the discussion's own path", async () => {
    const pending = vi.spyOn(api, "myPending").mockResolvedValue({
      items: [
        {
          kind: "human_step",
          id: "r1",
          what: "Ship 1.2?",
          where: { work_item_id: "w1", work_item_key: "REC-12" },
          since: "2026-11-10T08:00:00Z",
          decision: { method: "POST", path: "/work-items/w1/decisions", url: "/tickets/REC-12" },
        },
      ],
    } as never);
    mocks.streamTurn.mockResolvedValue(undefined);
    wrap(<AskThread id="c1" conversation={said as never} />);
    // S63-91: the requests wait in one folded bar above the box; opening it lists them, each with its button.
    fireEvent.click(await screen.findByRole("button", { name: "1 waiting for your decision" }));
    fireEvent.click(screen.getByRole("button", { name: "Prepare my answer" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "Prepare my answer for REC-12", expect.anything(), expect.anything(), expect.anything());
    pending.mockRestore();
  });

  it("sends the Prepare message in French to a French reader, from the catalogue", async () => {
    window.localStorage.setItem("tranibor.locale", "fr");
    const pending = vi.spyOn(api, "myPending").mockResolvedValue({
      items: [
        {
          kind: "human_step",
          id: "r1",
          what: "Ship 1.2?",
          where: { work_item_id: "w1", work_item_key: "REC-12" },
          since: "2026-11-10T08:00:00Z",
          decision: { method: "POST", path: "/work-items/w1/decisions", url: "/tickets/REC-12" },
        },
      ],
    } as never);
    mocks.streamTurn.mockResolvedValue(undefined);
    try {
      wrap(<AskThread id="c1" conversation={said as never} />);
      // S63-91: the folded bar opens first.
      fireEvent.click(await screen.findByRole("button", { name: "1 en attente de votre décision" })); // lang: fr-ok
      fireEvent.click(screen.getByRole("button", { name: /Prépare/ })); // lang: fr-ok
      await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
      expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "Prépare ma réponse pour REC-12", expect.anything(), expect.anything(), expect.anything()); // lang: fr-ok
    } finally {
      window.localStorage.removeItem("tranibor.locale");
      pending.mockRestore();
    }
  });

  it("offers nothing when no request waits for the person", async () => {
    const pending = vi.spyOn(api, "myPending").mockResolvedValue({ items: [] } as never);
    wrap(<AskThread id="c1" conversation={said as never} />);
    await waitFor(() => expect(pending).toHaveBeenCalled());
    expect(screen.queryByTestId("prepare-answer")).toBeNull();
    pending.mockRestore();
  });
});

describe("what the discussion follows (S63-65)", () => {
  it("shows a note the platform wrote apart from the exchange, with no actions on it", () => {
    const conversation = { ...said, messages: [...said.messages, { role: "note", content: "LEG-88 moved to Waiting for Legal approval [Open]" }] };
    wrap(<AskThread id="c1" conversation={conversation as never} />);
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("LEG-88 moved to Waiting for Legal approval [Open]");
    expect(screen.getAllByText("Assistant")).toHaveLength(1);
    expect(within(note).queryByRole("button")).toBeNull();
  });

  it("says a note from the catalogue in French, and keeps the English when the server sent no phrase (S63-110)", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      const phrase = { key: "note.moved_open", params: { key: "LEG-88", state: "waiting legal" } };
      const conversation = {
        ...said,
        messages: [
          ...said.messages,
          { role: "note", content: "LEG-88 moved to waiting legal [Open]", phrase },
          { role: "note", content: "A note an older server wrote" },
        ],
      };
      wrap(<AskThread id="c1" conversation={conversation as never} />);
      const [first, second] = screen.getAllByRole("note");
      expect(first).toHaveTextContent("LEG-88 est passé à waiting legal [Ouvert]"); // lang: fr-ok
      expect(second).toHaveTextContent("A note an older server wrote");
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });
});
