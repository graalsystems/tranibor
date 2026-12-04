import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DiscussionSidebar, bucketOf, filterOf, isNewDiscussionShortcut, shortAge } from "@/components/ask/discussion-sidebar";
import { LOCALE_KEY } from "@/lib/i18n";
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
  window.localStorage.removeItem(LOCALE_KEY);
  mocks.myConversations.mockResolvedValue({ items: [row("a")], meta: { has_more: false } });
});

describe("the discussions of Ask (S63-55, light rows S63-90)", () => {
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

  it("shows a light row: the title linking to /ask, how long ago, a waiting dot, no retention far from its end", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [row("a", { scope_name: "Billing API", needs_ok: true, last_activity_at: new Date(Date.now() - 3 * 3600_000).toISOString() })],
      meta: { has_more: false },
    });
    mount("a");
    const link = await screen.findByRole("link", { name: "Talk a" });
    expect(link).toHaveAttribute("href", "/ask/a");
    expect(link).toHaveAttribute("aria-current", "page");
    // The focus is in the tooltip, not on the line.
    expect(link).toHaveAttribute("title", "Talk a · Billing API");
    const item = screen.getByTestId("discussion-row");
    expect(within(item).getByText("Needs your OK")).toHaveClass("sr-only");
    expect(within(item).getByText("3 h")).toBeInTheDocument();
    expect(within(item).queryByText(/Kept|Expires/)).not.toBeInTheDocument();
    // No row is a bordered card; the open one is marked by its background.
    expect(item).not.toHaveClass("border");
    expect(item).toHaveClass("bg-surface-sunken");
    // Its actions wait in one menu: no button of its own on the line.
    expect(within(item).getAllByRole("button")).toHaveLength(1);
    expect(within(item).getByRole("button", { name: "More actions for Talk a" })).toHaveAttribute("aria-haspopup", "menu");
  });

  it("says the retention only when a week or less is left", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [row("a", { retention_days_left: 3 }), row("b", { retention_days_left: 8 })],
      meta: { has_more: false },
    });
    mount();
    const [a, b] = await screen.findAllByTestId("discussion-row");
    expect(within(a!).getByText("Expires in 3 d")).toHaveAttribute("title", "This discussion is deleted in 3 days.");
    expect(within(b!).queryByText(/Expires/)).not.toBeInTheDocument();
  });

  it("marks a pinned discussion with a pin glyph", async () => {
    mocks.myConversations.mockResolvedValue({ items: [row("a", { pinned: true }), row("b")], meta: { has_more: false } });
    mount();
    const [a, b] = await screen.findAllByTestId("discussion-row");
    expect(a!.querySelector("svg.lucide-pin")).not.toBeNull();
    expect(b!.querySelector("svg.lucide-pin")).toBeNull();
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
    // No "All" chip: pressing the filter again lets go of it.
    expect(screen.queryByRole("button", { name: "All" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pinned" }));
    expect(screen.getByRole("button", { name: "Pinned" })).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(mocks.myConversations).toHaveBeenLastCalledWith({ q: "rates", cursor: null }));
  });

  it("opens the menu from the keyboard, moves with the arrows and gives the focus back on Escape", async () => {
    mount();
    const trigger = await screen.findByRole("button", { name: "More actions for Talk a" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual(["Pin", "Rename", "Delete"]);
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowUp" });
    expect(items[2]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "Home" });
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("pins a discussion from its menu", async () => {
    mocks.updateConversation.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Pin" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("a", { pinned: true }));
  });

  it("renames inline, refuses an empty title without calling the API, and Escape keeps the old one", async () => {
    mocks.updateConversation.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const field = screen.getByLabelText("Discussion title");
    await waitFor(() => expect(field).toHaveFocus());
    fireEvent.change(field, { target: { value: "  " } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByText("A title cannot be empty.")).toBeInTheDocument();
    expect(mocks.updateConversation).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "Rates review" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("a", { title: "Rates review" }));

    mocks.updateConversation.mockClear();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const again = screen.getByLabelText("Discussion title");
    fireEvent.change(again, { target: { value: "Dropped" } });
    fireEvent.keyDown(again, { key: "Escape" });
    fireEvent.blur(again);
    expect(await screen.findByRole("link", { name: "Talk a" })).toBeInTheDocument();
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("saves a changed title when the field loses the focus", async () => {
    mocks.updateConversation.mockResolvedValue({});
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const field = screen.getByLabelText("Discussion title");
    fireEvent.change(field, { target: { value: "Rates review" } });
    fireEvent.blur(field);
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("a", { title: "Rates review" }));
  });

  it("deletes only after a confirmation in a small dialog, and Cancel deletes nothing", async () => {
    mocks.deleteConversation.mockResolvedValue(undefined);
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    const dialog = screen.getByRole("dialog", { name: "Delete this discussion?" });
    expect(within(dialog).getByText("Talk a")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(mocks.deleteConversation).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(mocks.deleteConversation).toHaveBeenCalledWith("a"));
  });

  it("keeps the dialog open when the deletion is refused: a plain sentence, the server's words only behind Details", async () => {
    mocks.deleteConversation.mockRejectedValue(new Error("Internal Server Error (correlation id 7f3a)"));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Talk a" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    const alert = await within(screen.getByRole("dialog")).findByRole("alert");
    expect(within(alert).getByText("The discussion could not be deleted. Try again in a moment.")).toBeVisible();
    // The technical cause is there for whoever asks for it, folded away by default.
    const details = alert.querySelector("details")!;
    expect(details).not.toHaveAttribute("open");
    expect(within(details).getByText("Details").tagName).toBe("SUMMARY");
    expect(within(details).getByTestId("confirmation-detail")).toHaveTextContent("Internal Server Error (correlation id 7f3a)");
    expect(alert.firstElementChild).not.toHaveTextContent(/correlation|Internal Server Error/);
  });

  it("says a refused deletion in French, with its details behind \"Détails\"", async () => { // lang: fr-ok
    window.localStorage.setItem(LOCALE_KEY, "fr");
    mocks.deleteConversation.mockRejectedValue(new Error("Conversation is locked"));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Plus d'actions pour Talk a" })); // lang: fr-ok
    fireEvent.click(screen.getByRole("menuitem", { name: "Supprimer" })); // lang: fr-ok
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Supprimer" })); // lang: fr-ok
    const alert = await within(screen.getByRole("dialog")).findByRole("alert");
    expect(alert.firstElementChild).toHaveTextContent("La discussion n'a pas pu être supprimée. Réessayez dans un instant."); // lang: fr-ok
    expect(within(alert).getByText("Détails").tagName).toBe("SUMMARY"); // lang: fr-ok
  });

  it("keeps the expiry warning in sight on the open discussion, the \"⋯\" beside it; a plain age gives way", async () => {
    mocks.myConversations.mockResolvedValue({
      items: [row("a", { retention_days_left: 3 }), row("b", { last_activity_at: new Date(Date.now() - 3 * 3600_000).toISOString() })],
      meta: { has_more: false },
    });
    const view = mount("a");
    const [a] = await screen.findAllByTestId("discussion-row");
    const warning = within(a!).getByTestId("discussion-age");
    expect(warning).toHaveTextContent("Expires in 3 d");
    // Never hidden: not on the open row, not on hover, not while its menu has the focus.
    expect(warning.className).not.toMatch(/(^|\s)(\S+:)?invisible/);
    // The "⋯" sits beside the warning instead of over it.
    const menu = within(a!).getByRole("button", { name: "More actions for Talk a" }).closest("[class*='opacity']")!;
    expect(menu).toHaveClass("static");
    expect(menu).not.toHaveClass("absolute");

    // The open row without a warning hides only its age, where the "⋯" stands.
    view.unmount();
    mount("b");
    const [, b] = await screen.findAllByTestId("discussion-row");
    expect(within(b!).getByTestId("discussion-age")).toHaveClass("invisible");
  });

  it("keeps the filters on one line, with short French labels", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    mount();
    const group = await screen.findByTestId("discussion-filters");
    expect(group).toHaveClass("flex-nowrap");
    expect(group).not.toHaveClass("flex-wrap");
    const labels = within(group).getAllByRole("button").map((b) => b.textContent);
    expect(labels).toEqual(["Projets", "Tickets", "À valider", "Épinglées"]); // lang: fr-ok
    for (const button of within(group).getAllByRole("button")) expect(button).toHaveClass("whitespace-nowrap");
  });

  it("leaves the thread when the open discussion is deleted, and only then", async () => {
    mocks.deleteConversation.mockResolvedValue(undefined);
    mocks.myConversations.mockResolvedValue({ items: [row("a"), row("b")], meta: { has_more: false } });
    mount("a");
    await screen.findAllByTestId("discussion-row");
    const remove = async (title: string) => {
      fireEvent.click(screen.getByRole("button", { name: `More actions for ${title}` }));
      fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    };
    await remove("Talk b");
    await waitFor(() => expect(mocks.deleteConversation).toHaveBeenCalledWith("b"));
    expect(nav.push).not.toHaveBeenCalled();
    await remove("Talk a");
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask"));
  });

  it("starts a new discussion from the top of the list, its shortcut in the tooltip, Assistants at the foot", async () => {
    mount();
    const start = screen.getByRole("link", { name: /New discussion/ });
    expect(start).toHaveAttribute("href", "/ask");
    expect(start).toHaveAttribute("title", "New discussion (Ctrl+Shift+O)");
    expect(start).toHaveAttribute("aria-keyshortcuts", "Control+Shift+O Meta+Shift+O");
    // It comes before the search field.
    expect(start.compareDocumentPosition(screen.getByRole("searchbox")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("link", { name: "Assistants" })).toHaveAttribute("href", "/assistants");
  });

  it("knows the new-discussion shortcut, and nothing else for it", () => {
    const key = (over: Partial<KeyboardEvent>) => ({ key: "O", ctrlKey: false, metaKey: false, altKey: false, shiftKey: true, isComposing: false, ...over });
    expect(isNewDiscussionShortcut(key({ ctrlKey: true }))).toBe(true);
    expect(isNewDiscussionShortcut(key({ metaKey: true, key: "o" }))).toBe(true);
    expect(isNewDiscussionShortcut(key({ ctrlKey: true, shiftKey: false }))).toBe(false);
    expect(isNewDiscussionShortcut(key({ ctrlKey: true, altKey: true }))).toBe(false);
    expect(isNewDiscussionShortcut(key({}))).toBe(false);
    expect(isNewDiscussionShortcut(key({ ctrlKey: true, isComposing: true }))).toBe(false);
  });

  it("says how long ago in a few characters", () => {
    const t = (key: string, values?: Record<string, string | number>) => `${key}:${values?.n ?? ""}`;
    const now = Date.parse("2026-12-02T12:00:00Z");
    const at = (ms: number) => new Date(now - ms).toISOString();
    expect(shortAge(t as never, at(20_000), now)).toBe("ask.ageNow:");
    expect(shortAge(t as never, at(5 * 60_000), now)).toBe("ask.ageMinutes:5");
    expect(shortAge(t as never, at(3 * 3600_000), now)).toBe("ask.ageHours:3");
    expect(shortAge(t as never, at(2 * 86400_000), now)).toBe("ask.ageDays:2");
    expect(shortAge(t as never, at(20 * 86400_000), now)).not.toContain("ask.");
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
