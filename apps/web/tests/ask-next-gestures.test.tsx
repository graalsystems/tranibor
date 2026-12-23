// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConversationView } from "@/components/assistants/conversation-view";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});

const source = { n: 2, kind: "document", title: "Rate policy of the whole group, revised for the coming year", url: "https://docs.example.com/p", read_at: "2026-11-10T08:01:00Z" };
const long = `Rates rose because the policy changed [2]. ${"The new rule applies to every renewal. ".repeat(8)}`;
const answer = { role: "assistant", content: long, sources: [{ ...source, n: 1, title: "Unread" }, source], response: 1 };
const question = { role: "user", content: "Why did rates move?", at: "2026-11-10T08:00:00Z" };
const base = {
  id: "c1", title: "Rates", org: "acme", assistant: "ask", agent: "ask", agent_version: 1, status: "open", turns: 1, cost_usd: 0,
  created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z", messages: [question, answer],
};
const action = { id: "a1", conversation_id: "c1", need: "tranibor", operation: "create_work_item", arguments: {}, summary: "Open a ticket", status: "executed", created_at: "2026-11-10T08:00:30Z" };

function show(conversation: object = {}, actions: object[] = []) {
  mocks.conversation.mockResolvedValue({ ...base, ...conversation });
  mocks.conversationActions.mockResolvedValue({ items: actions });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConversationView id="c1" />
    </QueryClientProvider>,
  );
}
const answered = (over: object) => ({ messages: [question, { ...answer, ...over }] });

/** The gestures' names, once the discussion and its proposals are read. */
async function gestures(): Promise<string[]> {
  await screen.findAllByTestId("answer");
  await waitFor(() => expect(mocks.conversationActions).toHaveBeenCalled());
  await new Promise((done) => setTimeout(done, 20));
  const list = screen.queryByTestId("next-gestures");
  return list ? within(list).getAllByRole("button").map((b) => b.textContent ?? "") : [];
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
});

const TICKET = "Make a ticket of it";
const DOCUMENT = "Make a document of it";
const LOOK = "Look further into Rate policy of the whole group, revised for the…";

describe("the next gestures of an answer", () => {
  it("offers three, the cited source's title cut, and fills the box without sending or erasing", async () => {
    show();
    expect(await gestures()).toEqual([TICKET, DOCUMENT, LOOK]);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "also" } });
    fireEvent.click(screen.getByRole("button", { name: LOOK }));
    expect(box).toHaveValue(`also\nLook further into ${source.title}`);
    fireEvent.change(box, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: TICKET }));
    expect(box).toHaveValue(TICKET);
    expect(mocks.streamTurn).not.toHaveBeenCalled();
  });

  it("offers them under the last answer only", async () => {
    show({ messages: [question, answer, question, answer] });
    await gestures();
    expect(screen.getAllByTestId("next-gestures")).toHaveLength(1);
    expect(within(screen.getAllByTestId("answer")[1]!).getByTestId("next-gestures")).toBeInTheDocument();
  });

  it.each([
    ["a ticket was made of this answer", {}, [action], [DOCUMENT, LOOK]],
    ["an older ticket is another answer's", {}, [{ ...action, created_at: "2026-11-09T08:00:00Z" }], [TICKET, DOCUMENT, LOOK]],
    ["it already produced an artifact", answered({ artifacts: [{ id: "f1", name: "note", version: 1 }] }), [], [TICKET, LOOK]],
    ["another assistant writes no document", { assistant: "coach" }, [], [TICKET, LOOK]],
    ["no source is cited", answered({ content: long.replace("[2]", "") }), [], [TICKET, DOCUMENT]],
    ["the answer is very short", answered({ content: "Yes [2]." }), [], [LOOK]],
    ["a proposal waits", {}, [{ ...action, status: "proposed" }], []],
    ["a decision is asked", answered({ decisions: [{ work_item: "w1", request: "r1" }] }), [], []],
    ["the answer was stopped", { messages: [question, answer, question, { role: "note", content: "Stopped.", phrase: { key: "note.stopped" } }] }, [], []],
    ["the question has no answer", { messages: [question, answer, question] }, [], []],
    ["the discussion is closed", { status: "closed" }, [], []],
  ])("follows what there is: %s", async (_why, conversation, actions, expected) => {
    vi.spyOn(api, "workItem").mockRejectedValue(new Error("none"));
    show(conversation, actions);
    expect(await gestures()).toEqual(expected);
  });

  it("has none while an answer runs, nor after one that failed", async () => {
    let fail!: (cause: Error) => void;
    mocks.streamTurn.mockReturnValue(new Promise((_done, reject) => (fail = reject)));
    show();
    expect(await gestures()).toHaveLength(3);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "again" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(screen.queryByTestId("next-gestures")).not.toBeInTheDocument());
    fail(new Error("the gateway is down"));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByTestId("next-gestures")).not.toBeInTheDocument();
  });
});

describe("what a discussion is about, in its head", () => {
  it("names the project and links to it", async () => {
    vi.spyOn(api, "project").mockResolvedValue({ org: "acme", slug: "billing", name: "Billing" } as never);
    show({ scope_kind: "project", scope_ref: "p1", scope_name: "Billing" });
    const link = await screen.findByRole("link", { name: "Billing" });
    expect(link).toHaveAttribute("href", "/p/billing");
    expect(screen.getByTestId("about")).toHaveTextContent("About Billing");
  });

  it("names the work item by its key and links to it", async () => {
    vi.spyOn(api, "workItem").mockResolvedValue({ project_slug: "billing", tracker_key: "BILL-4", closed_at: "2026-11-01T00:00:00Z" } as never);
    show({ scope_kind: "work_item", scope_ref: "w1", scope_name: "BILL-4 Credit notes" });
    expect(await screen.findByRole("link", { name: "BILL-4" })).toHaveAttribute("href", "/p/billing/items/BILL-4");
  });

  it.each([{ scope_kind: "organisation" }, { scope_kind: "project", scope_ref: "p1", scope_name: null }])(
    "says nothing for %o",
    async (conversation) => {
      show(conversation);
      await screen.findAllByTestId("answer");
      expect(screen.queryByTestId("about")).not.toBeInTheDocument();
    },
  );
});
