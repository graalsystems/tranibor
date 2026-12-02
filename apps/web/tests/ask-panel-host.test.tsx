// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskField } from "@/components/ask/ask-field";
import { AskPanelProvider, isAskShortcut } from "@/components/ask/ask-panel";
import { AskPanelHost, continuingKey } from "@/components/ask/ask-panel-host";
import { DiscussionsAbout } from "@/components/ask/discussions-about";

const nav = vi.hoisted(() => ({ pathname: "/p/rec/items/w1" }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => nav.pathname }));
vi.mock("next/link", () => ({
  default: ({ href, children, onClick }: { href: string; children: React.ReactNode; onClick?: () => void }) => (
    <a href={href} onClick={onClick}>{children}</a>
  ),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  openDiscussion: vi.fn(),
  discussionsAbout: vi.fn(),
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
  project: vi.fn(),
  workItem: vi.fn(),
}));
vi.mock("@/lib/ask-api", () => ({ openDiscussion: mocks.openDiscussion, discussionsAbout: mocks.discussionsAbout }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return {
    ...real,
    assistantsApi: { ...real.assistantsApi, conversation: mocks.conversation, conversationActions: mocks.conversationActions, myAssistants: mocks.myAssistants, memory: mocks.memory },
    streamTurn: mocks.streamTurn,
    followTurn: mocks.followTurn,
  };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, project: mocks.project, workItem: mocks.workItem } };
});

const base = { title: null, agent: "analyst", agent_version: 1, status: "open", turns: 0, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
const ticket = { ...base, id: "c-ticket", scope_kind: "work_item", scope_ref: "w1", messages: [] };
const earlier = { ...base, id: "c-old", scope_kind: "work_item", scope_ref: "w1", turns: 1, messages: [{ role: "user", content: "Why is it late?" }, { role: "assistant", content: "A review is pending." }] };
const projectConv = { ...base, id: "c-project", scope_kind: "project", scope_ref: "p-id", messages: [] };
const everything = { ...base, id: "c-all", scope_kind: "organisation", messages: [] };

function app() {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AskPanelProvider>
        <AskField />
        <input aria-label="elsewhere" />
        <AskPanelHost />
      </AskPanelProvider>
    </QueryClientProvider>
  );
}

function press(key: string, init: KeyboardEventInit = {}, target: Element | Window = window) {
  fireEvent.keyDown(target, { key, ...init });
}

beforeEach(() => {
  vi.clearAllMocks();
  nav.pathname = "/p/rec/items/w1";
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
  mocks.project.mockResolvedValue({ id: "p-id", slug: "rec", name: "Recruitment" });
  mocks.workItem.mockResolvedValue({ id: "w1", tracker_key: "REC-12" });
  mocks.openDiscussion.mockResolvedValue(ticket);
  mocks.conversation.mockImplementation(async (id: string) => ({ c: ticket, "c-ticket": ticket, "c-old": earlier, "c-project": projectConv, "c-all": everything })[id]);
  mocks.streamTurn.mockResolvedValue(undefined);
});
afterEach(() => cleanup());

describe("the keyboard", () => {
  it("opens on Ctrl+K and Ctrl+/ anywhere, and on a bare / only outside a field", () => {
    const field = document.createElement("input");
    const area = document.createElement("textarea");
    expect(isAskShortcut({ key: "k", ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: field })).toBe(true);
    expect(isAskShortcut({ key: "/", ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: area })).toBe(true);
    expect(isAskShortcut({ key: "/", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: document.body })).toBe(true);
    expect(isAskShortcut({ key: "/", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: field })).toBe(false);
    expect(isAskShortcut({ key: "/", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: area })).toBe(false);
    expect(isAskShortcut({ key: "/", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: true, target: document.body })).toBe(false);
  });

  it("opens the panel from the page, and does not when the person types a slash in a field", async () => {
    render(app());
    expect(screen.queryByRole("complementary")).toBeNull();
    press("/", {}, screen.getByLabelText("elsewhere"));
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(mocks.openDiscussion).not.toHaveBeenCalled();
    press("k", { ctrlKey: true });
    expect(await screen.findByRole("complementary", { name: "Ask" })).toBeTruthy();
  });

  it("opens from the field in the top bar", async () => {
    render(app());
    fireEvent.click(screen.getByTestId("ask-field"));
    expect(await screen.findByRole("complementary", { name: "Ask" })).toBeTruthy();
  });
});

describe("the panel", () => {
  it("opens the latest open discussion about the page, once, and sends turns detached", async () => {
    render(app());
    press("/");
    await screen.findByTestId("composer");
    expect(mocks.openDiscussion).toHaveBeenCalledTimes(1);
    expect(mocks.openDiscussion).toHaveBeenCalledWith({ kind: "work_item", ref: "w1" }, { org: "northwind", reuse: true });
    const box = screen.getByLabelText("Message");
    await waitFor(() => expect(document.activeElement).toBe(box));
    fireEvent.change(box, { target: { value: "hello" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn.mock.calls[0]![0]).toBe("c-ticket");
    expect(mocks.streamTurn.mock.calls[0]![1]).toBe("hello");
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ detach: true });
  });

  it("says it continues a discussion, and starts a new one on request", async () => {
    mocks.openDiscussion.mockResolvedValueOnce(earlier);
    render(app());
    press("/");
    expect(await screen.findByText(/Continuing/)).toBeTruthy();
    mocks.openDiscussion.mockResolvedValueOnce(ticket);
    fireEvent.click(screen.getByRole("button", { name: "New discussion" }));
    await waitFor(() => expect(mocks.openDiscussion).toHaveBeenCalledTimes(2));
    expect(mocks.openDiscussion).toHaveBeenLastCalledWith({ kind: "work_item", ref: "w1" }, { org: "northwind", reuse: false });
    await waitFor(() => expect(screen.queryByText(/Continuing/)).toBeNull());
  });

  it("shows the focus, lets the person change it, and notes the change in the thread", async () => {
    render(app());
    press("/");
    const chip = (await screen.findByTestId("ask-focus")) as HTMLSelectElement;
    await waitFor(() => expect(chip.value).toBe("work_item"));
    expect(Array.from(chip.options).map((o) => o.text)).toEqual(["Everything", "Recruitment", "REC-12"]);
    mocks.openDiscussion.mockResolvedValueOnce(projectConv);
    fireEvent.change(chip, { target: { value: "project" } });
    await waitFor(() => expect(mocks.openDiscussion).toHaveBeenLastCalledWith({ kind: "project", ref: "rec" }, { org: "northwind", reuse: true }));
    expect(await screen.findByText("Now about: Recruitment")).toBeTruthy();
    await waitFor(() => expect((screen.getByTestId("ask-focus") as HTMLSelectElement).value).toBe("project"));
  });

  it("links to the full page of the discussion, and never puts a question in a URL", async () => {
    render(app());
    press("/");
    const link = await screen.findByRole("link", { name: "Open full page" });
    expect(link.getAttribute("href")).toBe("/ask/c-ticket");
    expect(link.getAttribute("href")).not.toContain("?");
  });

  it("keeps its discussion across a navigation, without opening another", async () => {
    const view = render(app());
    press("/");
    await screen.findByTestId("composer");
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "half-typed" } });
    nav.pathname = "/p/rec";
    view.rerender(app());
    expect(screen.getByLabelText("Message")).toBe(box);
    expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe("half-typed");
    expect(mocks.openDiscussion).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("complementary", { name: "Ask" })).toBeTruthy();
  });

  it("opens the new page's discussion when it is reopened on another page", async () => {
    mocks.openDiscussion.mockResolvedValueOnce(earlier);
    const view = render(app());
    press("/");
    expect(await screen.findByText(/Continuing/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
    nav.pathname = "/p/rec";
    view.rerender(app());
    mocks.openDiscussion.mockResolvedValueOnce(projectConv);
    press("/");
    await waitFor(() => expect(mocks.openDiscussion).toHaveBeenLastCalledWith({ kind: "project", ref: "rec" }, { org: "northwind", reuse: true }));
    expect(mocks.openDiscussion).toHaveBeenCalledTimes(2);
    await waitFor(() => expect((screen.getByTestId("ask-focus") as HTMLSelectElement).value).toBe("project"));
  });

  it("reopens on the same page without opening another discussion", async () => {
    mocks.openDiscussion.mockResolvedValueOnce(earlier);
    render(app());
    press("/");
    await screen.findByText(/Continuing/);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("complementary")).toBeNull());
    press("/");
    await screen.findByText(/Continuing/);
    expect(mocks.openDiscussion).toHaveBeenCalledTimes(1);
  });

  it("is not drawn on the full Ask pages", async () => {
    nav.pathname = "/ask/c1";
    render(app());
    press("k", { ctrlKey: true });
    await act(async () => {});
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(mocks.openDiscussion).not.toHaveBeenCalled();
  });

  it("says when the discussion could not be opened, and tries again on request", async () => {
    mocks.openDiscussion.mockRejectedValueOnce(new Error("offline"));
    render(app());
    press("/");
    expect(await screen.findByText("The discussion could not be opened.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByTestId("composer");
    expect(mocks.openDiscussion).toHaveBeenCalledTimes(2);
  });
});

describe("how long ago", () => {
  it("says today, yesterday, or earlier", () => {
    const now = new Date(2026, 10, 12, 10, 0);
    expect(continuingKey(new Date(2026, 10, 12, 8, 0).toISOString(), now)).toBe("ask.continuingToday");
    expect(continuingKey(new Date(2026, 10, 11, 23, 0).toISOString(), now)).toBe("ask.continuingYesterday");
    expect(continuingKey(new Date(2026, 10, 9, 8, 0).toISOString(), now)).toBe("ask.continuingEarlier");
  });
});

describe("your discussions about this", () => {
  it("lists them, and opens one in the panel", async () => {
    mocks.discussionsAbout.mockResolvedValue({ items: [{ ...earlier, title: "Why is it late?" }] });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AskPanelProvider>
          <DiscussionsAbout focus={{ kind: "work_item", ref: "w1" }} />
          <AskPanelHost />
        </AskPanelProvider>
      </QueryClientProvider>,
    );
    expect(mocks.discussionsAbout).toHaveBeenCalledWith({ kind: "work_item", ref: "w1" });
    fireEvent.click(await screen.findByRole("button", { name: /Why is it late\?/ }));
    expect(await screen.findByRole("complementary", { name: "Ask" })).toBeTruthy();
    await waitFor(() => expect(mocks.conversation).toHaveBeenCalledWith("c-old"));
    expect(mocks.openDiscussion).not.toHaveBeenCalled();
  });

  it("reads the list again after a turn and after a new discussion in the panel", async () => {
    mocks.discussionsAbout.mockResolvedValue({ items: [] });
    mocks.openDiscussion.mockResolvedValue(earlier);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AskPanelProvider>
          <DiscussionsAbout focus={{ kind: "work_item", ref: "w1" }} />
          <AskPanelHost />
        </AskPanelProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(mocks.discussionsAbout).toHaveBeenCalledTimes(1));
    press("/");
    await screen.findByText(/Continuing/);
    // opening a discussion counts: the list is read again
    await waitFor(() => expect(mocks.discussionsAbout).toHaveBeenCalledTimes(2));
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "hello" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    // a turn that ended counts too
    await waitFor(() => expect(mocks.discussionsAbout).toHaveBeenCalledTimes(3));
  });

  it("says when there is none", async () => {
    mocks.discussionsAbout.mockResolvedValue({ items: [] });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DiscussionsAbout focus={{ kind: "project", ref: "rec" }} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/None yet/)).toBeTruthy();
  });
});
