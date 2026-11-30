import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AssistantsList } from "@/components/assistants/assistants-list";
import { ConversationList } from "@/components/assistants/conversation-list";
import { DiscussPanel } from "@/components/assistants/discuss-panel";
import { ConversationView } from "@/components/assistants/conversation-view";

const push = vi.hoisted(() => vi.fn());
const attach = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, attachWorkItemFiles: attach } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/assistants" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  myAssistants: vi.fn(),
  openConversation: vi.fn(),
  myConversations: vi.fn(),
  deleteConversation: vi.fn(),
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  confirmAction: vi.fn(),
  refuseAction: vi.fn(),
  cancelTurn: vi.fn(),
  feedback: vi.fn(),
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
    await waitFor(() => expect(push).toHaveBeenCalledWith("/conversations/c9"));
    expect(mocks.openConversation).toHaveBeenCalledWith("northwind", "invest");
    expect(screen.getByRole("link", { name: "Memory, accounts and tasks" })).toHaveAttribute("href", "/assistants/northwind/invest");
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

  it("shows a refusal to open", async () => {
    mocks.openConversation.mockRejectedValue(new Error("not in the audience"));
    wrap(<AssistantsList />);
    fireEvent.click(await screen.findByRole("button", { name: "Converse" }));
    expect(await screen.findByText("not in the audience")).toBeInTheDocument();
  });
});

describe("my conversations", () => {
  it("lists and deletes", async () => {
    mocks.myConversations.mockResolvedValue({ items: [summary], meta: { has_more: false } });
    mocks.deleteConversation.mockResolvedValue(undefined);
    wrap(<ConversationList />);
    expect(await screen.findByRole("link", { name: "Rates" })).toHaveAttribute("href", "/conversations/c1");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(mocks.deleteConversation).toHaveBeenCalledWith("c1"));
  });

  it("says when there is none", async () => {
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    wrap(<ConversationList />);
    expect(await screen.findByText("No discussion yet")).toBeInTheDocument();
  });

  it("groups discussions by what they are about and shows what waits for me", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [
        { ...summary, id: "c1", title: "Rates" },
        { ...summary, id: "c2", title: "Budget", scope_kind: "project", scope_ref: "alpha", scope_name: "Alpha", pending_proposals: 2 },
        { ...summary, id: "c3", title: "Blocked?", scope_kind: "work_item", scope_ref: "w1", scope_name: "Fix login", pending_proposals: 1 },
      ],
      meta: { has_more: false },
    });
    wrap(<ConversationList />);
    expect(await screen.findByRole("region", { name: "Everything" })).toHaveTextContent("Rates");
    expect(screen.getByRole("region", { name: "Projects" })).toHaveTextContent("Alpha");
    expect(screen.getByRole("region", { name: "Tickets" })).toHaveTextContent("Fix login");
    expect(screen.getByText("2 waiting for your OK")).toBeInTheDocument();
    expect(screen.getByText("Waiting for your OK")).toBeInTheDocument();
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
    mocks.feedback.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Rates rose", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByLabelText("Citations")).toHaveTextContent("Investment policy · v3");
    expect(screen.getByRole("link", { name: "Connect your bank account" })).toHaveAttribute(
      "href",
      "/me/connected-accounts/bank/connect?org=northwind",
    );
    fireEvent.click(screen.getByRole("button", { name: "Bad answer" }));
    fireEvent.change(screen.getByLabelText("Comment"), { target: { value: "wrong rate" } });
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await waitFor(() => expect(mocks.feedback).toHaveBeenCalledWith("northwind", "c1", { rating: "down", comment: "wrong rate" }));
    expect(await screen.findByText("Thank you for your feedback.")).toBeInTheDocument();
  });

  it("sends the feedback to the conversation's organisation, not the session's", async () => {
    mocks.conversation.mockResolvedValue({ ...said, org: "acme" });
    mocks.feedback.mockResolvedValue({});
    wrap(<ConversationView id="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Good answer" }));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    await waitFor(() => expect(mocks.feedback).toHaveBeenCalledWith("acme", "c1", { rating: "up", comment: null }));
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
    mocks.feedback.mockRejectedValue(new Error("session closed"));
    wrap(<ConversationView id="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Good answer" }));
    fireEvent.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByText("session closed")).toBeInTheDocument();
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
    expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "hi", expect.anything(), expect.anything());
    mocks.conversation.mockResolvedValue({ ...summary, messages: [{ role: "user", content: "hi" }, { role: "assistant", content: "Hello **world**" }] });
    finish();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument());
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
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(mocks.cancelTurn).toHaveBeenCalledWith("c1"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a failed turn and the accounts an answer asks to connect", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.streamTurn.mockImplementation(
      async (_i: string, _t: string, h: { onDone: (a: unknown) => void; onError: (m: string) => void }) => {
        h.onDone({ status: "failed", missing_accounts: [{ need: "bank", connect_url: "https://x/me/connected-accounts/bank/connect?org=northwind" }] });
        h.onError("the turn failed");
      },
    );
    wrap(<ConversationView id="c1" />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("the turn failed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connect your bank account" })).toBeInTheDocument();
  });

  it("shows a refusal raised before the stream", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.streamTurn.mockRejectedValue(new Error("not in the audience any more"));
    wrap(<ConversationView id="c1" />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("not in the audience any more")).toBeInTheDocument();
  });

  it("shows a write as a card to confirm, and another to refuse", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    const action = (id: string) => ({ id, conversation_id: "c1", need: "orders", operation: "place_order", arguments: { isin: "FR001" }, summary: `Buy ${id}`, status: "proposed", created_at: "2026-11-10T08:00:00Z" });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1"), action("a2"), { ...action("a3"), status: "executed" }] });
    mocks.confirmAction.mockResolvedValue({});
    mocks.refuseAction.mockRejectedValue(new Error("already decided"));
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByText("Buy a1")).toBeInTheDocument();
    // A decided write is no card any more: it is said as done, with its approval when the console holds one.
    expect(screen.queryAllByRole("button", { name: "Confirm" })).toHaveLength(2);
    expect(screen.getByText("Buy a3")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Confirm" })[0]!);
    await waitFor(() => expect(mocks.confirmAction).toHaveBeenCalledWith("c1", "a1"));
    fireEvent.click(screen.getAllByRole("button", { name: "Refuse" })[1]!);
    // A refusal says why: the button that runs it is dead until a reason is typed (ADR 0154 §7).
    const confirmation = within(screen.getByTestId("confirmation"));
    const run = confirmation.getByRole("button", { name: "Refuse" });
    expect(run).toBeDisabled();
    fireEvent.click(run);
    expect(mocks.refuseAction).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Why you refuse it/), { target: { value: "  wrong supplier " } });
    fireEvent.click(confirmation.getByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(mocks.refuseAction).toHaveBeenCalledWith("c1", "a2", "wrong supplier"));
    expect(await screen.findByText("already decided")).toBeInTheDocument();
  });

  it("links a write that waits for a console approval to that approval", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({
      items: [
        { id: "g1", conversation_id: "c1", need: "orders", operation: "place_order", arguments: {}, summary: "Buy g1", status: "governed", result: { action: "x", decision_path: "/p/billing-api/actions/x" }, created_at: "2026-11-10T08:00:00Z" },
      ],
    });
    wrap(<ConversationView id="c1" />);
    const link = await screen.findByRole("link", { name: "See the approval" });
    expect(link).toHaveAttribute("href", "/p/billing-api/actions/x");
  });

  it("shows the diff the source previewed on a write's card, and none when there is none", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    const action = (id: string, diff: unknown) => ({ id, conversation_id: "c1", need: "orders", operation: "place_order", arguments: {}, summary: `Buy ${id}`, status: "proposed", diff, created_at: "2026-11-10T08:00:00Z" });
    mocks.conversationActions.mockResolvedValue({ items: [action("a1", { cash: { before: 100, after: 40 } }), action("a2", null)] });
    wrap(<ConversationView id="c1" />);
    await screen.findByText("Buy a1");
    const diffs = screen.getAllByTestId("action-diff");
    expect(diffs).toHaveLength(1);
    expect(diffs[0]).toHaveTextContent('"after": 40');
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

describe("discussing a project or a ticket", () => {
  const ready = { ...assistant(), default_for: ["project"] };

  it("opens a discussion about the project, with the answering assistant chosen for it", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [assistant(), ready] });
    mocks.myConversations.mockResolvedValue({ items: [{ ...summary, id: "c5", title: "Budget" }], meta: { has_more: false } });
    mocks.openConversation.mockResolvedValue({ ...summary, id: "c9" });
    wrap(<DiscussPanel scope={{ kind: "project", ref: "alpha" }} subject="Alpha" />);
    expect(await screen.findByRole("link", { name: "Budget" })).toHaveAttribute("href", "/conversations/c5");
    expect(mocks.myConversations).toHaveBeenCalledWith({ kind: "project", ref: "alpha" });
    fireEvent.click(screen.getByRole("button", { name: "What changed in this project this week?" }));
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/conversations/c9?ask=What%20changed%20in%20this%20project%20this%20week%3F"),
    );
    expect(mocks.openConversation).toHaveBeenCalledWith("northwind", "invest", undefined, { kind: "project", ref: "alpha" });
  });

  it("lets the person widen the subject to everything before asking", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [ready] });
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    mocks.openConversation.mockResolvedValue({ ...summary, id: "c9" });
    wrap(<DiscussPanel scope={{ kind: "work_item", ref: "w1" }} subject="PROJ-42" />);
    fireEvent.click(await screen.findByRole("button", { name: "Everything" }));
    fireEvent.click(screen.getByRole("button", { name: "Which decisions are waiting for me?" }));
    await waitFor(() => expect(mocks.openConversation).toHaveBeenCalledWith("northwind", "invest", undefined, { kind: "organisation" }));
  });

  it("sends files dropped on a ticket discussion to the work item, and only there", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [ready] });
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    attach.mockResolvedValue(undefined);
    const onChanged = vi.fn();
    wrap(
      <DiscussPanel
        scope={{ kind: "work_item", ref: "w1" }}
        subject="PROJ-42"
        files={{ itemId: "w1", rule: { accept: ["markdown"], min: 0, max: 3 }, onChanged }}
      />,
    );
    const input = (await screen.findByLabelText("Add files to this ticket")) as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["# spec"], "spec.md", { type: "text/markdown" })] } });
    fireEvent.click(await screen.findByRole("button", { name: "Add to the ticket" }));
    await waitFor(() => expect(attach).toHaveBeenCalledWith("w1", [expect.objectContaining({ name: "spec.md" })]));
    expect(onChanged).toHaveBeenCalled();
    expect(await screen.findByText("1 file added to the ticket.")).toBeInTheDocument();
  });

  it("offers no drop zone when the workflow takes no files", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [ready] });
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    wrap(<DiscussPanel scope={{ kind: "work_item", ref: "w1" }} subject="PROJ-42" />);
    await screen.findByLabelText("Ask the assistant");
    expect(screen.queryByLabelText("Add files to this ticket")).not.toBeInTheDocument();
  });

  it("says so when no assistant is available", async () => {
    mocks.myAssistants.mockResolvedValue({ items: [assistant("incomplete")] });
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    wrap(<DiscussPanel scope={{ kind: "project", ref: "alpha" }} subject="Alpha" />);
    expect(await screen.findByText(/No assistant is available to you yet/)).toBeInTheDocument();
  });

  it("sends the first question once when the page opens with one", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, scope_kind: "project", scope_name: "Alpha", messages: [] });
    mocks.streamTurn.mockResolvedValue(undefined);
    wrap(<ConversationView id="c1" ask="Why is it late?" />);
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledWith("c1", "Why is it late?", expect.anything(), expect.anything()));
    expect(await screen.findByText(/About Alpha/)).toBeInTheDocument();
    expect(mocks.streamTurn).toHaveBeenCalledTimes(1);
  });
});
