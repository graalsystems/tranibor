import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DiscussionSidebar, bucketOf, filterOf } from "@/components/ask/discussion-sidebar";
import nextConfig from "../next.config.mjs";

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => ({ push: nav.push }),
}));

const mocks = vi.hoisted(() => ({
  myConversations: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const row = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  title: `Talk ${id}`,
  agent: "analyst",
  agent_version: 1,
  status: "idle",
  turns: 2,
  cost_usd: 0,
  created_at: "2026-11-10T08:00:00Z",
  last_activity_at: new Date().toISOString(),
  pinned: false,
  needs_ok: false,
  retention_days_left: 80,
  retention_days: 90,
  ...over,
});

function mount(selected?: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DiscussionSidebar selected={selected} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.myConversations.mockResolvedValue({ items: [row("a")], meta: { has_more: false } });
});

describe("the discussions of Ask (S63-55)", () => {
  it("groups by pin then recency", () => {
    const now = Date.parse("2026-12-02T12:00:00Z");
    const at = (days: number) => new Date(now - days * 86400000).toISOString();
    expect(bucketOf({ pinned: true, last_activity_at: at(30) }, now)).toBe("pinned");
    expect(bucketOf({ pinned: false, last_activity_at: at(0.2) }, now)).toBe("today");
    expect(bucketOf({ pinned: false, last_activity_at: at(3) }, now)).toBe("week");
    expect(bucketOf({ pinned: false, last_activity_at: at(9) }, now)).toBe("older");
  });

  it("asks the server for each filter, never filtering by hand", () => {
    expect(filterOf("all", "")).toEqual({ q: "" });
    expect(filterOf("project", "x")).toEqual({ q: "x", scope_kind: "project" });
    expect(filterOf("work_item", "")).toEqual({ q: "", scope_kind: "work_item" });
    expect(filterOf("needs_ok", "")).toEqual({ q: "", needs_ok: true });
    expect(filterOf("pinned", "")).toEqual({ q: "", pinned: true });
  });

  it("shows the row: title linking to /ask, focus chip, badge, retention", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [row("a", { scope_name: "Billing API", needs_ok: true })],
      meta: { has_more: false },
    });
    mount("a");
    const link = await screen.findByRole("link", { name: "Talk a" });
    expect(link).toHaveAttribute("href", "/ask/a");
    expect(link).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Billing API")).toBeInTheDocument();
    const item = screen.getByTestId("discussion-row");
    expect(within(item).getByText("Needs your OK")).toBeInTheDocument();
    expect(within(item).getByText("Kept 90 days")).toBeInTheDocument();
  });

  it("badges a row whose follow-through waits for a decision or has news (S63-65)", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [row("a", { followed_waiting: 1, followed_changed: 1 }), row("b", { followed_waiting: 0, followed_changed: 0 })],
      meta: { has_more: false },
    });
    mount();
    await screen.findByText("Talk a");
    const [first, quiet] = screen.getAllByTestId("discussion-row") as [HTMLElement, HTMLElement];
    expect(within(first).getByText("Waiting for a decision")).toBeInTheDocument();
    expect(within(first).getByText("News on what it started")).toBeInTheDocument();
    expect(within(quiet).queryByText("Waiting for a decision")).toBeNull();
    expect(within(quiet).queryByText("News on what it started")).toBeNull();
  });

  it("searches after a pause and filters through the API", async () => {
    mount();
    await screen.findByText("Talk a");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "rates" } });
    await waitFor(() => expect(mocks.myConversations).toHaveBeenLastCalledWith(expect.objectContaining({ q: "rates" })));
    fireEvent.click(screen.getByRole("button", { name: "Needs your OK" }));
    await waitFor(() => expect(mocks.myConversations).toHaveBeenLastCalledWith(expect.objectContaining({ needs_ok: true })));
    fireEvent.click(screen.getByRole("button", { name: "Pinned" }));
    await waitFor(() => expect(mocks.myConversations).toHaveBeenLastCalledWith(expect.objectContaining({ pinned: true })));
  });

  it("pins a discussion", async () => {
    mocks.updateConversation.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Pin" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("a", { pinned: true }));
  });

  it("renames inline, and refuses an empty title without calling the API", async () => {
    mocks.updateConversation.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    const field = screen.getByLabelText("Discussion title");
    fireEvent.change(field, { target: { value: "  " } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByText("A title cannot be empty.")).toBeInTheDocument();
    expect(mocks.updateConversation).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "Rates review" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("a", { title: "Rates review" }));
  });

  it("deletes only after a confirmation", async () => {
    mocks.deleteConversation.mockResolvedValue(undefined);
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(mocks.deleteConversation).not.toHaveBeenCalled();
    const confirmation = screen.getByTestId("confirmation");
    fireEvent.click(within(confirmation).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(mocks.deleteConversation).toHaveBeenCalledWith("a"));
  });

  it("leaves the thread when the open discussion is deleted, and only then", async () => {
    mocks.deleteConversation.mockResolvedValue(undefined);
    mocks.myConversations.mockResolvedValue({ items: [row("a"), row("b")], meta: { has_more: false } });
    mount("a");
    const rows = await screen.findAllByTestId("discussion-row");
    fireEvent.click(within(rows[1]!).getByRole("button", { name: "Delete" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(mocks.deleteConversation).toHaveBeenCalledWith("b"));
    expect(nav.push).not.toHaveBeenCalled();
    fireEvent.click(within(rows[0]!).getByRole("button", { name: "Delete" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask"));
  });

  it("pages with the server's cursor", async () => {
    mocks.myConversations
      .mockResolvedValueOnce({ items: [row("a")], meta: { has_more: true, next_cursor: "c2" } })
      .mockResolvedValueOnce({ items: [row("b")], meta: { has_more: false } });
    mount();
    await screen.findByText("Talk a");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Show more" })));
    expect(await screen.findByText("Talk b")).toBeInTheDocument();
    expect(mocks.myConversations).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: "c2" }));
  });

  it("says when nothing matches", async () => {
    mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
    mount();
    expect(await screen.findByText(/No discussion yet/)).toBeInTheDocument();
  });

  it("the old addresses lead to Ask, id and query kept", async () => {
    const redirects = (await nextConfig.redirects!()) as { source: string; destination: string }[];
    expect(redirects).toContainEqual(expect.objectContaining({ source: "/conversations", destination: "/ask" }));
    expect(redirects).toContainEqual(expect.objectContaining({ source: "/conversations/:id", destination: "/ask/:id" }));
  });
});
