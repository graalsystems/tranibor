import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AssistantsList } from "@/components/assistants/assistants-list";
import { ConversationView } from "@/components/assistants/conversation-view";
import { LOCALE_KEY } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { en } from "@/lib/i18n/en";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/assistants" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  myAssistants: vi.fn(),
  openConversation: vi.fn(),
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  confirmAction: vi.fn(),
  refuseAction: vi.fn(),
  proposeActionAgain: vi.fn(),
  cancelTurn: vi.fn(),
  conversationFeedback: vi.fn(),
  memory: vi.fn(),
  memoryAction: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
  );
}

const assistant = (status = "ready") => ({
  org: "northwind",
  slug: "invest",
  name: "investment-assistant",
  display_name: "Investment assistant",
  description: "Explains markets",
  status,
  memory_spaces: [{ name: "preferred_sources", scope: "user", kind: "facts" }],
  tasks: [],
  needs: [],
});

const summary = { id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 2, cost_usd: 0.12, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.myAssistants.mockResolvedValue({ items: [assistant()] });
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "preferred_sources", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
});

describe("the assistants of my audience", () => {
  it("lists them and opens a conversation", async () => {
    mocks.openConversation.mockResolvedValue({ ...summary, id: "c9" });
    wrap(<AssistantsList />);
    expect(await screen.findByText("Investment assistant")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Converse" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/ask/c9"));
    expect(mocks.openConversation).toHaveBeenCalledWith("northwind", "invest");
    expect(screen.getByRole("link", { name: "Memory, accounts and tasks" })).toHaveAttribute("href", "/assistants/northwind/invest");
  });

  it("leads to my event rules from the page header (S89-71)", async () => {
    wrap(<AssistantsList />);
    expect(await screen.findByRole("link", { name: "Event rules" })).toHaveAttribute("href", "/me/event-rules");
  });

  it("does not offer to converse with an assistant that is not ready, and says when there is none", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [assistant("incomplete")] });
    const first = wrap(<AssistantsList />);
    expect(await screen.findByRole("button", { name: "Converse" })).toBeDisabled();
    first.unmount();
    mocks.myAssistants.mockResolvedValue({ items: [] });
    wrap(<AssistantsList />);
    expect(await screen.findByText("No assistant yet")).toBeInTheDocument();
  });

  it("opens an assistant's page from its title, and offers to manage it only to those who manage it", async () => {
    mocks.myAssistants.mockResolvedValue({
      items: [
        { ...assistant(), can_manage: true },
        { ...assistant(), slug: "other", display_name: "Other assistant", can_manage: false },
      ],
    });
    wrap(<AssistantsList />);
    expect(await screen.findByRole("link", { name: "Investment assistant" })).toHaveAttribute(
      "href",
      "/assistants/northwind/invest",
    );
    expect(screen.getByRole("link", { name: "Other assistant" })).toHaveAttribute("href", "/assistants/northwind/other");
    const manage = screen.getAllByRole("link", { name: "Manage" });
    expect(manage).toHaveLength(1);
    expect(manage[0]).toHaveAttribute("href", "/assistants/manage/invest");
  });

  it("shows a refusal to open", async () => {
    mocks.openConversation.mockRejectedValue(new Error("not in the audience"));
    wrap(<AssistantsList />);
    fireEvent.click(await screen.findByRole("button", { name: "Converse" }));
    expect(await screen.findByText("not in the audience")).toBeInTheDocument();
  });
});

describe("a conversation", () => {
  const said = {
    ...summary,
    messages: [
      { role: "user", content: "Why did rates move?" },
      { role: "assistant", content: "**Rates rose** [Investment policy, 3]. Connect: /me/connected-accounts/bank/connect?org=northwind" },
    ],
  };

  it("renders markdown, citations, a connect link, and sends a thumb with its comment", async () => {
    mocks.conversation.mockResolvedValue(said);
    mocks.conversationFeedback.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Rates rose", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByLabelText("Citations")).toHaveTextContent("Investment policy · v3");
    expect(screen.getByRole("link", { name: "Connect Bank" })).toHaveAttribute(
      "href",
      "/me/connected-accounts/bank/connect?org=northwind&return=%2Fassistants",
    );
    fireEvent.click(screen.getByRole("button", { name: "Bad answer" }));
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "wrong rate" } });
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenCalledWith("c1", { rating: "down", comment: "wrong rate" }));
    expect(await screen.findByText("Thank you for your feedback.")).toBeInTheDocument();
  });

  it("names the answer a thumb is for by its number, so a replaced exchange does not shift it", async () => {
    mocks.conversation.mockResolvedValue({ ...said, messages: [...said.messages, { role: "user", content: "And now?" }, { role: "assistant", content: "Flat.", response: 3 }] });
    mocks.conversationFeedback.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Flat.");
    fireEvent.click(screen.getAllByRole("button", { name: "Good answer" })[1]!);
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenCalledWith("c1", { rating: "up", comment: null, response: 3 }));
  });

  it("shows the memory proposals of the assistant the conversation carries, with no hint in the link", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, org: "northwind", assistant: "invest", messages: [] });
    mocks.memory.mockResolvedValue({
      space: "preferred_sources",
      scope: "user",
      kind: "facts",
      writes: "agent_proposes",
      subjects: [{ subject: null, facts: [{ id: "f1", content: "Prefers Reuters", status: "proposed", pinned: false }], profiles: [] }],
    });
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Prefers Reuters")).toBeInTheDocument();
  });

  it("shows a refused thumb", async () => {
    mocks.conversation.mockResolvedValue(said);
    mocks.conversationFeedback.mockRejectedValue(new Error("session closed"));
    wrap(<ConversationView id="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Good answer" }));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByText("Your feedback could not be sent.")).toBeInTheDocument();
  });

  it("streams the answer as it comes, then reads the conversation again", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(
      async (_id: string, _text: string, handlers: { onDelta: (t: string) => void; onDone: (a: { status: string }) => void }) => {
        handlers.onDelta("Hello ");
        handlers.onDelta("**world**");
        await new Promise<void>((resolve) => (finish = resolve));
        handlers.onDone({ status: "completed" });
      },
    );
    wrap(<ConversationView id="c1" />);
    await screen.findByLabelText("Message");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("world", { selector: "strong" })).toBeInTheDocument();
    // The discussion's page sends its turns detached (ADR 0154 §4): opening another discussion, reloading or closing
    // the tab no longer cancels a turn that was reading (found in production, 2026-12-21).
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "hi", expect.anything(), expect.anything(), { detach: true });
    mocks.conversation.mockResolvedValue({ ...summary, messages: [{ role: "user", content: "hi" }, { role: "assistant", content: "Hello **world**" }] });
    finish();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument());
    expect(mocks.conversation).toHaveBeenCalledTimes(2);
  });

  it("cancels a running turn", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.cancelTurn.mockResolvedValue(summary);
    mocks.streamTurn.mockImplementation(
      (_id: string, _text: string, _handlers: unknown, signal: AbortSignal) =>
        new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))),
    );
    wrap(<ConversationView id="c1" />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() => expect(mocks.cancelTurn).toHaveBeenCalledWith("c1"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a failed turn and the accounts an answer asks to connect", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.streamTurn.mockImplementation(
      async (_i: string, _t: string, h: { onDone: (a: unknown) => void; onError: (m: string, code?: string) => void }) => {
        h.onDone({ status: "failed", missing_accounts: [{ need: "bank", connect_url: "https://x/me/connected-accounts/bank/connect?org=northwind" }] });
        h.onError("the turn failed", "budget_exhausted");
      },
    );
    wrap(<ConversationView id="c1" />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    // The server's English is not shown: the code has its own message, with what the person can do (S63-47).
    expect(await screen.findByText(en["ask.error.budget_exhausted"])).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connect Bank" })).toBeInTheDocument();
  });

  it("shows a refusal raised before the stream", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.streamTurn.mockRejectedValue(new ApiError(409, { title: "Assistant unavailable", detail: "not in the audience any more", code: "assistant_unavailable" }));
    wrap(<ConversationView id="c1" />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(en["ask.error.assistant_unavailable"])).toBeInTheDocument();
    expect(screen.queryByText("not in the audience any more")).not.toBeInTheDocument();
  });

  describe("a conversation placed on the person's runner (S89-41)", () => {
    const usage = { model: "claude (subscription)", provider_model: "claude", input_tokens: 10, output_tokens: 5, tool_calls: 0, cost_usd: 0, duration_s: 2 };
    const onRunner = {
      ...said,
      placement: "personal_runner",
      messages: [said.messages[0], { ...said.messages[1], usage }],
    };

    it("says where it runs, and shows no dollar figure for an answer", async () => {
      mocks.conversation.mockResolvedValue(onRunner);
      wrap(<ConversationView id="c1" />);
      const where = await screen.findByTestId("conversation-placement");
      expect(where).toHaveTextContent(en["ask.placement.runner"]);
      expect(where).toHaveTextContent("Runs on your runner, on your Claude subscription");
      fireEvent.click(await screen.findByRole("button", { name: "Details of this answer" }));
      const details = screen.getByTestId("answer-details");
      expect(details).toHaveTextContent("Tools called0");
      expect(details).not.toHaveTextContent("Cost");
      expect(details).not.toHaveTextContent("$");
    });

    it("says nothing of a runner for a conversation on the platform, and keeps its cost", async () => {
      mocks.conversation.mockResolvedValue({ ...onRunner, placement: "platform", messages: [said.messages[0], { ...said.messages[1], usage: { ...usage, cost_usd: 0.11 } }] });
      wrap(<ConversationView id="c1" />);
      fireEvent.click(await screen.findByRole("button", { name: "Details of this answer" }));
      expect(screen.queryByTestId("conversation-placement")).not.toBeInTheDocument();
      expect(screen.getByTestId("answer-details")).toHaveTextContent("$0.11");
    });

    const reasons = ["runner_offline", "runner_lost", "runner_unsupported", "subscription_limited", "subscription_unauthorized", "timeout", "not_ready", "agent_error", "lease_lost"] as const;

    it.each(reasons)("tells a person why a turn failed %s, in its own message", async (code) => {
      mocks.conversation.mockResolvedValue({ ...onRunner, messages: [] });
      mocks.streamTurn.mockImplementation(async (_i: string, _t: string, h: { onDone: (a: unknown) => void }) => {
        h.onDone({ status: "failed", error: { code, message: "English for the logs" } });
      });
      wrap(<ConversationView id="c1" />);
      fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      const key = `ask.error.${code}` as keyof typeof en;
      expect(await screen.findByText(en[key])).toBeInTheDocument();
      expect(en[key]).not.toBe(en["ask.error.unknown"]);
      expect(screen.queryByText("English for the logs")).not.toBeInTheDocument();
    });

    it("has a different message for each reason", () => {
      expect(new Set(reasons.map((c) => en[`ask.error.${c}` as keyof typeof en])).size).toBe(reasons.length);
    });
  });

  const action = (id: string, extra: Record<string, unknown> = {}) => ({
    id,
    conversation_id: "c1",
    need: "orders",
    operation: "place_order",
    arguments: { isin: "FR001" },
    summary: `Buy ${id}`,
    status: "proposed",
    created_at: "2026-11-10T08:00:00Z",
    ...extra,
  });
  const preview = (title: string, extra: Record<string, unknown> = {}) => ({
    title,
    lines: [{ label: "Where", value: "Orders" }],
    form: null,
    warnings: [],
    restricted: false,
    ...extra,
  });

  it("shows each proposal as its own card with one Confirm, and no batch control", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({
      items: [action("a1", { preview: preview("Buy one") }), action("a2", { preview: preview("Buy two") }), action("a3", { status: "executed" })],
    });
    mocks.confirmAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Buy one")).toBeInTheDocument();
    const cards = screen.getAllByTestId("proposal-card");
    expect(cards).toHaveLength(2);
    for (const card of cards) expect(within(card).getAllByRole("button", { name: "Confirm" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Confirm" })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /all|batch|every/i })).not.toBeInTheDocument();
    expect(screen.queryByText("Buy a3")).not.toBeInTheDocument();
    fireEvent.click(within(cards[0]!).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(mocks.confirmAction).toHaveBeenCalledWith("c1", "a1", undefined));
    expect(mocks.confirmAction).toHaveBeenCalledTimes(1);
  });

  it("says a proposal has expired, offers it again without Confirm, and hides one a later proposal replaced (S102-30)", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValueOnce({
      items: [
        action("a0", { status: "expired", renewal: null, preview: preview("Buy an old one") }),
        action("a1", { status: "expired", renewal: "available", preview: preview("Buy one") }),
      ],
    });
    mocks.conversationActions.mockResolvedValue({
      items: [action("a2", { preview: preview("Buy one"), expires_at: "2026-12-28T14:04:00Z" })],
    });
    mocks.proposeActionAgain.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    const card = await screen.findByTestId("proposal-expired");
    expect(card).toHaveTextContent("Expired proposal");
    expect(screen.queryByText("Buy an old one")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).not.toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Propose again" }));
    await waitFor(() => expect(mocks.proposeActionAgain).toHaveBeenCalledWith("c1", "a1"));
    expect(await screen.findByRole("button", { name: "Confirm" })).toBeInTheDocument();
    expect(screen.getByTestId("proposal-card")).toHaveTextContent(/To confirm before .*2026/);
    expect(screen.queryByTestId("proposal-expired")).not.toBeInTheDocument();
  });

  it("offers only to ask or to remove when what an expired proposal showed may have changed (S102-30)", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { status: "expired", renewal: "ask_again", preview: preview("Buy one") })] });
    mocks.refuseAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    const card = await screen.findByTestId("proposal-expired");
    expect(card).toHaveTextContent("ask for it again in the discussion");
    expect(within(card).queryByRole("button", { name: "Propose again" })).not.toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(mocks.refuseAction).toHaveBeenCalledWith("c1", "a1", "Expired"));
  });

  it("turns a card that expired under the person's eyes into the expired one, never the server's sentence (S102-30)", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValueOnce({ items: [action("a1", { preview: preview("Buy one") })] });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { status: "expired", renewal: "available", preview: preview("Buy one") })] });
    mocks.confirmAction.mockRejectedValue(new ApiError(409, { detail: "action a1 expired: it must be proposed again", code: "action_expired" }));
    wrap(<ConversationView id="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("button", { name: "Propose again" })).toBeInTheDocument();
    expect(screen.queryByText(/must be proposed again/)).not.toBeInTheDocument();
  });

  it("keeps a write whose account was not connected as a card with a Connect link and Confirm again (S63-121)", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    const unsent = action("a1", {
      status: "confirmed",
      executed_at: null,
      preview: preview("Create issue"),
      result: { status_code: 200, body: { type: "account_not_connected", connect_url: "https://x.test/me/connected-accounts/fournisseur/connect?org=northwind" } },
    });
    // A confirmed write that failed another way (the source answered 502) is not offered again.
    const doubt = action("a2", { status: "confirmed", executed_at: null, preview: preview("Create other"), result: { status_code: 502, body: {} } });
    mocks.conversationActions.mockResolvedValue({ items: [unsent, doubt] });
    mocks.confirmAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    const card = await screen.findByTestId("proposal-card");
    expect(screen.getAllByTestId("proposal-card")).toHaveLength(1);
    expect(within(card).getByTestId("proposal-not-connected")).toHaveTextContent("Not sent: your Fournisseur account is not connected");
    const link = within(card).getByRole("link", { name: "Connect Fournisseur" });
    expect(link.getAttribute("href")).toContain("/me/connected-accounts/fournisseur/connect?org=northwind");
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(mocks.confirmAction).toHaveBeenCalledWith("c1", "a1", undefined));
  });

  it("says a proposal in plain words: the server's preview, never the tool name nor JSON", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({
      items: [action("a1", { preview: preview("Create a work item", { warnings: ["Restricted knowledge"], restricted: true }) }), action("a2")],
    });
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Create a work item");
    const [withPreview, without] = screen.getAllByTestId("proposal-card");
    const text = withPreview!.textContent ?? "";
    expect(text).toContain("Restricted knowledge");
    // A card without a preview falls back to the assistant's summary, still without tool names.
    expect(without!.textContent).toContain("Buy a2");
    expect(without!.textContent).not.toContain("place_order");
    for (const banned of ["place_order", "orders ·", "FR001", "{", "}", "create_work_item", "item_action", "save_to_ticket", "propose_work_item"]) {
      expect(text).not.toContain(banned);
    }
    expect(screen.queryByTestId("action-diff")).not.toBeInTheDocument();
  });

  it("cancels with a quick reason in English, or with a typed one that is required", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: preview("Buy one") }), action("a2", { preview: preview("Buy two") })] });
    mocks.refuseAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Buy one");
    const [first, second] = screen.getAllByTestId("proposal-card");
    fireEvent.click(within(first!).getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(first!).getByRole("button", { name: "Wrong project" }));
    await waitFor(() => expect(mocks.refuseAction).toHaveBeenCalledWith("c1", "a1", "Wrong project"));
    fireEvent.click(within(second!).getByRole("button", { name: "Cancel" }));
    for (const quick of ["Not now", "Wrong project", "Wrong details"]) expect(within(second!).getByRole("button", { name: quick })).toBeInTheDocument();
    fireEvent.click(within(second!).getByRole("button", { name: "Other…" }));
    const send = within(second!).getByRole("button", { name: "Cancel with this reason" });
    expect(send).toBeDisabled();
    fireEvent.change(within(second!).getByLabelText("Your reason"), { target: { value: "  budget is frozen " } });
    fireEvent.click(send);
    await waitFor(() => expect(mocks.refuseAction).toHaveBeenCalledWith("c1", "a2", "budget is frozen"));
  });

  it("shows a refused cancellation's error on the card", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: preview("Buy one") })] });
    mocks.refuseAction.mockRejectedValue(new Error("already decided"));
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Buy one");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(await screen.findByText("already decided")).toBeInTheDocument();
  });

  it("sends the edits of the form with Confirm, and blocks Confirm while a required field is empty", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    const form = {
      title: "Renew the lease",
      title_max: 200,
      fields: [
        { name: "amount", label: "Amount", type: "number", required: true, value: 12 },
        { name: "note", label: "Note", type: "string", required: false, value: "first" },
      ],
    };
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: preview("Create a work item", { form }) })] });
    mocks.confirmAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Create a work item");
    fireEvent.change(screen.getByLabelText("Amount *"), { target: { value: "" } });
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Amount *"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Title *"), { target: { value: "Renew it" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(mocks.confirmAction).toHaveBeenCalledWith("c1", "a1", { title: "Renew it", fields: { amount: 30, note: "first" } }),
    );
  });

  it("shows a receipt with a link once it is done", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({
      items: [action("a1", { status: "executed", receipt: { text: "Created LEG-88", href: "/p/legal/items/w1" } }), action("a2", { status: "executed" })],
    });
    wrap(<ConversationView id="c1" />);
    const receipt = await screen.findByTestId("proposal-receipt");
    expect(receipt).toHaveTextContent("Created LEG-88 · Open");
    expect(within(receipt).getByRole("link", { name: "Open" })).toHaveAttribute("href", "/p/legal/items/w1");
    expect(screen.getByText("Done from this conversation")).toBeInTheDocument();
    expect(screen.getAllByTestId("proposal-receipt")).toHaveLength(1);
  });

  it("lists what was done the latest first, each with when, and folds the older ones", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    const done = (n: number) =>
      action(`a${n}`, { status: "executed", executed_at: `2026-11-1${n}T08:00:00Z`, receipt: { text: `Started: version ${n}`, href: `/p/me/items/w${n}` } });
    mocks.conversationActions.mockResolvedValue({ items: [1, 2, 3, 4, 5].map(done) });
    const { unmount } = wrap(<ConversationView id="c1" />);
    const receipts = await screen.findAllByTestId("proposal-receipt");
    expect(receipts.map((r) => r.textContent)).toEqual([5, 4, 3, 2, 1].map((n) => `Started: version ${n} · Open`));
    expect(receipts[0]!.closest("li")!.querySelector("time")).toHaveAttribute("datetime", "2026-11-15T08:00:00Z");
    const earlier = screen.getByTestId("receipts-earlier");
    expect(earlier).not.toHaveAttribute("open");
    expect(within(earlier).getByText("2 earlier actions")).toBeInTheDocument();
    expect(within(earlier).getAllByTestId("proposal-receipt")).toHaveLength(2);
    unmount();

    // One line past the limit is shown, not folded.
    mocks.conversationActions.mockResolvedValue({ items: [1, 2, 3, 4].map(done) });
    wrap(<ConversationView id="c1" />);
    expect(await screen.findAllByTestId("proposal-receipt")).toHaveLength(4);
    expect(screen.queryByTestId("receipts-earlier")).toBeNull();
  });

  describe("in the person's language (S63-96)", () => {
    // What the server sends for a request in a project (S63-95): the English text and, next to it, the keys.
    const phrased = preview("Create a request in Legal", {
      title_phrase: { key: "title.create_request_in", params: { where: "Legal" } },
      lines: [
        { label: "Where", value: "Legal", label_key: "label.where" },
        { label: "Requester", value: "You", label_key: "label.requester", value_phrase: { key: "value.you", params: {} } },
        {
          label: "What happens",
          value: "A ticket is created in the project and its first step starts. You are the requester.",
          label_key: "label.what_happens",
          value_phrase: { key: "value.work_item_happens", params: { where: "" } },
        },
        { label: "Due date", value: "2026-12-24" },
      ],
      warnings: ["May contain content from “HR”. The new ticket will be marked restricted."],
      warning_phrases: [{ key: "warning.restricted_content", params: { names: "“HR”" } }],
      restricted: true,
    });

    function inFrench(run: () => Promise<void>) {
      return async () => {
        window.localStorage.setItem(LOCALE_KEY, "fr");
        try {
          await run();
        } finally {
          window.localStorage.removeItem(LOCALE_KEY);
        }
      };
    }

    it(
      "says the server's title, labels, values and warnings from their keys, never its English",
      inFrench(async () => {
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: phrased })] });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        const text = card.textContent ?? "";
        expect(text).toContain("Créer une demande dans Legal"); // lang: fr-ok
        expect(text).toContain("Demandeur"); // lang: fr-ok
        expect(text).toContain("Vous"); // lang: fr-ok
        // an empty parameter reads as the catalogue's words, not as a hole
        expect(text).toContain("Un ticket est créé dans le projet et sa première étape démarre."); // lang: fr-ok
        expect(text).toContain("Peut contenir du contenu de “HR”. Le nouveau ticket sera marqué restreint."); // lang: fr-ok
        expect(text).toContain("Restreint"); // lang: fr-ok
        // the person's own words and a label made from a field's name stay as the server sent them
        expect(text).toContain("Due date");
        expect(text).toContain("Legal");
        for (const english of ["Create a request", "Requester", "What happens", "May contain content", "You are the requester"]) {
          expect(text).not.toContain(english);
        }
      }),
    );

    it(
      "says a task's title from the manifest's French description, else its English one (S63-113)",
      inFrench(async () => {
        const launch = preview("Research a question in the background.", {
          title_phrase: null,
          title_i18n: { fr: "Rechercher une question en arrière-plan." }, // lang: fr-ok
          lines: [{ label: "Question", value: "Salaries in Lyon" }],
          warnings: [],
        });
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: launch })] });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        expect(card).toHaveTextContent("Rechercher une question en arrière-plan."); // lang: fr-ok
        expect(card.textContent).not.toContain("Research a question");
      }),
    );

    it("keeps a task's English description when its manifest has no text in the person's language (S63-113)", async () => {
      const launch = preview("Research a question in the background.", {
        title_phrase: null,
        title_i18n: { de: "Eine Frage im Hintergrund recherchieren" }, // lang: fr-ok (another language, not ours)
        lines: [],
        warnings: [],
      });
      mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
      mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: launch })] });
      wrap(<ConversationView id="c1" />);
      expect(await screen.findByTestId("proposal-card")).toHaveTextContent("Research a question in the background.");
    });

    it(
      "shows a source write's cannot-be-undone warning in French (S63-121)",
      inFrench(async () => {
        const write = preview("Delete issue", {
          warnings: ["Cannot be undone."],
          warning_phrases: [{ key: "warning.cannot_be_undone", params: {} }],
        });
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: write })] });
        wrap(<ConversationView id="c1" />);
        const text = (await screen.findByTestId("proposal-card")).textContent ?? "";
        expect(text).toContain("Irréversible."); // lang: fr-ok
        expect(text).not.toContain("Cannot be undone.");
      }),
    );

    it(
      "says a connector write's title and its 'Would change' lines from their keys (S63-113)",
      inFrench(async () => {
        const write = preview("Update issue", {
          title_phrase: { key: "title.write.update", params: { object: "issue" } },
          lines: [
            { label: "Would change: points", value: "3", label_key: "label.would_change", label_params: { field: "points" } },
            { label: "Would change: due date", value: "2026-12-24" }, // an older server: no key, English kept
          ],
          warnings: [],
        });
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: write })] });
        wrap(<ConversationView id="c1" />);
        const text = (await screen.findByTestId("proposal-card")).textContent ?? "";
        expect(text).toContain("Mettre à jour issue"); // lang: fr-ok
        expect(screen.getByTestId("proposal-changes")).toHaveTextContent("Ce qui changeraitpoints3"); // lang: fr-ok
        expect(text).not.toContain("Changerait : points"); // lang: fr-ok (said once, by the heading)
        expect(text).not.toContain("Would change: points");
        expect(text).toContain("Would change: due date");
      }),
    );

    it(
      "shows the card its source made in the person's language, its lists counted, its arguments folded (S63-186)",
      inFrench(async () => {
        const write = preview("Archive 3 companies", {
          title_i18n: { fr: "Archiver 3 sociétés" }, // lang: fr-ok
          lines: [
            { label: "Where", value: "Boondmanager", label_key: "label.where" },
            { label: "State", value: "Archived", label_i18n: { fr: "État" }, value_i18n: { fr: "Archivé" } }, // lang: fr-ok
          ],
          groups: [
            { title: "Client → Archived", title_i18n: { fr: "Client → Archivé" }, items: ["Contoso", "Northwind"] }, // lang: fr-ok
            { title: "Prospect → Archived", items: ["Fabrikam"] },
          ],
          details: [{ label: "Action", value: "bulk_update_records", label_key: "label.operation" }],
          warnings: [],
        });
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: write })] });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        expect(card).toHaveTextContent("Archiver 3 sociétés"); // lang: fr-ok
        expect(card).toHaveTextContent("ÉtatArchivé"); // lang: fr-ok
        const groups = within(card).getByTestId("proposal-groups");
        expect(groups).toHaveTextContent("Client → Archivé 2ContosoNorthwind"); // lang: fr-ok
        expect(groups).toHaveTextContent("Prospect → Archived 1Fabrikam");
        const details = within(card).getByTestId("proposal-details");
        expect(details).not.toHaveAttribute("open");
        expect(details).toHaveTextContent("Actionbulk_update_records"); // lang: fr-ok
      }),
    );

    it(
      "shows what a source changes as a difference, and several records as a table (S63-187)",
      inFrench(async () => {
        const write = preview("Change 2 companies", {
          lines: [{ label: "State", value: "Archived", before: "Client", label_i18n: { fr: "État" }, value_i18n: { fr: "Archivé" } }], // lang: fr-ok
          effect: "change",
          table: {
            columns: [{ label: "Name", label_i18n: { fr: "Nom" } }, { label: "Town" }], // lang: fr-ok
            rows: [
              [{ value: "Contoso" }, { value: "Lyon", before: "Paris" }],
              [{ value: "Northwind" }, { value: "Lille" }],
            ],
          },
          warnings: [],
        });
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({ items: [action("a1", { preview: write })] });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        const [line, cell] = within(card).getAllByTestId("proposal-difference");
        expect(line?.querySelector("del")).toHaveTextContent("Client");
        expect(line?.querySelector("ins")).toHaveTextContent("Archivé"); // lang: fr-ok
        expect(cell).toHaveTextContent("Avant : Paris→ Après : Lyon"); // lang: fr-ok (the colours are said too)
        const table = within(within(card).getByTestId("proposal-table")).getByRole("table");
        expect(within(table).getByRole("columnheader", { name: "Nom" })).toBeInTheDocument(); // lang: fr-ok
        expect(within(table).getAllByRole("row")).toHaveLength(3);
        expect(within(table).getAllByRole("cell", { name: "Modifié" })).toHaveLength(2); // lang: fr-ok
        expect(within(table).getByRole("cell", { name: "Lille" }).querySelector("del")).toBeNull();
      }),
    );

    it("keeps the server's English for a key the catalogue does not know, and when no key came", async () => {
      mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
      mocks.conversationActions.mockResolvedValue({
        items: [
          action("a1", {
            preview: preview("Archive the board", {
              title_phrase: { key: "title.archive_board", params: {} },
              lines: [{ label: "Board", value: "Q4", label_key: "label.board", value_phrase: { key: "value.board", params: {} } }],
              warnings: ["Ask the owner first."],
              warning_phrases: [],
            }),
          }),
        ],
      });
      wrap(<ConversationView id="c1" />);
      const card = await screen.findByTestId("proposal-card");
      expect(card).toHaveTextContent("Archive the board");
      expect(card).toHaveTextContent("Board");
      expect(card).toHaveTextContent("Q4");
      expect(card).toHaveTextContent("Ask the owner first.");
      expect(card.textContent).not.toContain("ask.phrase");
    });

    it(
      "says a receipt from its key",
      inFrench(async () => {
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({
          items: [
            action("a1", {
              status: "executed",
              receipt: { text: "Created LEG-88", href: "/p/legal/items/w1", phrase: { key: "receipt.created", params: { key: "LEG-88" } } },
            }),
          ],
        });
        wrap(<ConversationView id="c1" />);
        const receipt = await screen.findByTestId("proposal-receipt");
        expect(receipt).toHaveTextContent("LEG-88 créé · Ouvrir"); // lang: fr-ok
        expect(receipt.textContent).not.toContain("Created");
      }),
    );

    it(
      "says a task's summary and its receipt in the manifest's French, the question as typed (S63-116)",
      inFrench(async () => {
        const what = "Research a question in the background";
        const phrase = {
          key: "summary.task_asked",
          params: { what, question: "Salaries in Lyon" },
          i18n: { fr: { what: "Rechercher une question en arrière-plan" } }, // lang: fr-ok
        };
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({
          items: [
            action("a1", { summary: `${what}: Salaries in Lyon`, summary_phrase: phrase }),
            action("a2", {
              status: "executed",
              receipt: {
                text: `Started: ${what}`,
                href: "/p/me/items/w1",
                phrase: { key: "receipt.task_started", params: { what }, i18n: { fr: { what: "Rechercher une question en arrière-plan" } } }, // lang: fr-ok
              },
            }),
          ],
        });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        expect(card).toHaveTextContent("Rechercher une question en arrière-plan : Salaries in Lyon"); // lang: fr-ok
        expect(card.textContent).not.toContain("Research a question");
        const receipt = await screen.findByTestId("proposal-receipt");
        expect(receipt).toHaveTextContent("Lancée : Rechercher une question en arrière-plan"); // lang: fr-ok
        expect(receipt.textContent).not.toContain("Started");
      }),
    );

    it("keeps the English summary of a task when the phrase has no text in the person's language (S63-116)", async () => {
      const what = "Research a question in the background";
      mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
      mocks.conversationActions.mockResolvedValue({
        items: [action("a1", { summary: what, summary_phrase: { key: "summary.task", params: { what }, i18n: { de: { what: "x" } } } })],
      });
      wrap(<ConversationView id="c1" />);
      expect(await screen.findByTestId("proposal-card")).toHaveTextContent(what);
    });

    it(
      "shows the restricted mark of a proposal drafted after a restricted read in the person's language, not the summary's English one",
      inFrench(async () => {
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({
          items: [action("a1", { summary: "Pause LEG-88 [drafted after reading restricted content]", tainted_restricted: true })],
        });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        expect(card).toHaveTextContent("Pause LEG-88");
        expect(card).toHaveTextContent("Restreint"); // lang: fr-ok
        expect(card.textContent).not.toContain("drafted after reading restricted content");
      }),
    );

    it(
      "appends the catalogue mark to a marked summary phrase, in French (S63-126)",
      inFrench(async () => {
        mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
        mocks.conversationActions.mockResolvedValue({
          items: [
            action("a1", {
              summary: 'crm: createIssue({"title": "x"}) [drafted after reading restricted content]',
              tainted_restricted: true,
              summary_phrase: { key: "title.write.create", params: { object: "issue" }, marked: true },
            }),
          ],
        });
        wrap(<ConversationView id="c1" />);
        const card = await screen.findByTestId("proposal-card");
        expect(card).toHaveTextContent("Créer issue [Rédigé après la lecture de contenu restreint]"); // lang: fr-ok
        expect(card.textContent).not.toContain("createIssue");
        expect(card.textContent).not.toContain("drafted after reading restricted content");
      }),
    );

    it("appends the catalogue mark to a marked summary phrase, in English (S63-126)", async () => {
      mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
      mocks.conversationActions.mockResolvedValue({
        items: [
          action("a1", {
            summary: "x [drafted after reading restricted content]",
            tainted_restricted: true,
            summary_phrase: { key: "title.item_action.pause", params: { ticket: "LEG-88" }, marked: true },
          }),
        ],
      });
      wrap(<ConversationView id="c1" />);
      expect(await screen.findByTestId("proposal-card")).toHaveTextContent("Pause LEG-88 [Drafted after reading restricted content]");
    });

    it("leaves a summary alone when the action does not say it is marked", async () => {
      mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
      mocks.conversationActions.mockResolvedValue({ items: [action("a1", { summary: "Quote [drafted after reading restricted content]" })] });
      wrap(<ConversationView id="c1" />);
      const card = await screen.findByTestId("proposal-card");
      expect(card).toHaveTextContent("Quote [drafted after reading restricted content]");
      expect(within(card).queryByText("Restricted")).not.toBeInTheDocument();
    });
  });

  it("shows what the assistant proposes to remember, and decides it", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.memory.mockResolvedValue({
      space: "preferred_sources",
      scope: "user",
      kind: "facts",
      writes: "agent_proposes",
      subjects: [
        {
          subject: null,
          facts: [
            { id: "f1", content: "Prefers Reuters", status: "proposed", pinned: false },
            { id: "f2", content: "Already known", status: "confirmed", pinned: false },
          ],
          profiles: [{ version: 2, status: "proposed", document: { risk_tolerance: "low" } }],
        },
      ],
    });
    mocks.memoryAction.mockResolvedValue({});
    wrap(<ConversationView id="c1" assistant="northwind/invest" />);
    await screen.findByText("Prefers Reuters");
    const cards = screen.getByTestId("memory-proposals");
    expect(cards).toHaveTextContent("Prefers Reuters");
    expect(cards).not.toHaveTextContent("Already known");
    expect(cards).toHaveTextContent("risk_tolerance");
    const buttons = cards.querySelectorAll("button");
    fireEvent.click(buttons[0]!);
    await waitFor(() =>
      expect(mocks.memoryAction).toHaveBeenCalledWith("northwind", "invest", "preferred_sources", { action: "confirm", fact_id: "f1" }, undefined),
    );
    fireEvent.click(buttons[3]!);
    await waitFor(() =>
      expect(mocks.memoryAction).toHaveBeenCalledWith("northwind", "invest", "preferred_sources", { action: "reject", version: 2 }, undefined),
    );
  });
});
