// SPDX-License-Identifier: Apache-2.0
import { LOCALE_KEY } from "@/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskHome, firstName } from "@/components/ask/ask-home";
import { AskThread } from "@/components/ask/ask-thread";
import { WaitingBadge } from "@/components/ask/waiting";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/" }));

const mocks = vi.hoisted(() => ({
  suggestions: vi.fn(),
  waiting: vi.fn(),
  openDiscussion: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const item = (over: Record<string, unknown>) => ({
  kind: "decision", source: "human_step", id: "a", what: "Approve the rate change", where: { org: "northwind" },
  since: new Date(Date.now() - 2 * 86_400_000).toISOString(), due_at: null, open_path: "/p/alpha/items/w1#decision", ...over,
});
const list = {
  count: 4,
  items: [
    item({}),
    item({ id: "b", kind: "proposal", source: "conversation_action", what: "Close the account", open_path: "/ask/c9" }),
    item({ id: "c", source: "governed_action", what: "Release the payment", open_path: "/p/alpha/actions/7" }),
    item({ id: "d", what: "Fourth thing", open_path: "/p/alpha/items/w4#decision" }),
  ],
};

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.removeItem(LOCALE_KEY);
  mocks.waiting.mockResolvedValue(list);
  mocks.suggestions.mockResolvedValue({ about: "everything", items: [{ key: "stuck_everywhere", params: { count: 2 } }, { key: "from_the_future", params: {} }, { key: "decisions_waiting", params: { count: 3 } }] });
  mocks.openDiscussion.mockResolvedValue({ id: "c1" });
});
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the home's Ask box", () => {
  it("greets the person by first name, falling back to the address", () => {
    expect(firstName({ display_name: "Ada Lovelace", email: "ada@x.io" })).toBe("Ada");
    expect(firstName({ display_name: " ", email: "grace@x.io" })).toBe("grace");
  });

  it("shows the strip (three items and how many more) and the suggestions from their keys, skipping an unknown key", async () => {
    wrap(<AskHome me={{ display_name: "Ada Lovelace", email: "ada@x.io" }} org="northwind" />);
    expect(screen.getByRole("heading", { name: "Hello Ada" })).toBeInTheDocument();
    expect(await screen.findByText("Approve the rate change")).toBeInTheDocument();
    expect(screen.getByText("Release the payment")).toBeInTheDocument();
    expect(screen.queryByText("Fourth thing")).toBeNull();
    expect(screen.getByText(en["ask.home.needsOk"])).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Close the account/ })).toHaveAttribute("href", "/ask/c9");
    const chips = await screen.findAllByRole("button", { name: /\w/ , description: undefined });
    const texts = chips.map((b) => b.textContent);
    expect(texts).toContain(en["ask.suggest.decisions_waiting"].replace("{count}", "3"));
    expect(texts.filter((x) => x?.includes("from_the_future"))).toEqual([]);
    expect(mocks.suggestions).toHaveBeenCalledWith({ org: "northwind" });
  });

  it("has no strip when nothing waits", async () => {
    mocks.waiting.mockResolvedValue({ count: 0, items: [] });
    wrap(<AskHome me={{ display_name: "Ada", email: "a@x.io" }} org="northwind" />);
    await screen.findAllByRole("listitem");
    expect(screen.queryByText(en["ask.home.needsOk"])).toBeNull();
  });

  it("opens a discussion and goes to it with the chosen question as its first message", async () => {
    wrap(<AskHome me={{ display_name: "Ada", email: "a@x.io" }} org="northwind" />);
    const text = en["ask.suggest.decisions_waiting"].replace("{count}", "3");
    fireEvent.click(await screen.findByRole("button", { name: text }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/ask/c1?q=${encodeURIComponent(text)}`));
    expect(mocks.openDiscussion).toHaveBeenCalledExactlyOnceWith({ org: "northwind" });
  });

  it("does the same for a typed question", async () => {
    wrap(<AskHome me={{ display_name: "Ada", email: "a@x.io" }} org="northwind" />);
    const box = screen.getByPlaceholderText(en["ask.home.placeholder"]);
    fireEvent.change(box, { target: { value: "Why?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/ask/c1?q=Why%3F"));
  });

  it("says so when the discussion cannot be opened, and goes nowhere", async () => {
    mocks.openDiscussion.mockRejectedValueOnce(new Error("boom"));
    wrap(<AskHome me={{ display_name: "Ada", email: "a@x.io" }} org="northwind" />);
    const box = screen.getByPlaceholderText(en["ask.home.placeholder"]);
    fireEvent.change(box, { target: { value: "Again" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("speaks French when the language is French", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskHome me={{ display_name: "Ada Lovelace", email: "a@x.io" }} org="northwind" />);
    expect(await screen.findByRole("heading", { name: fr["ask.home.hello"].replace("{name}", "Ada") })).toBeInTheDocument();
    expect(await screen.findByText(fr["ask.home.needsOk"])).toBeInTheDocument();
  });
});

describe("the badge in the top bar", () => {
  it("shows the count, lists the items in a popover that open the right place, and closes on Escape", async () => {
    wrap(<WaitingBadge org="northwind" />);
    const badge = await screen.findByRole("button", { name: en["ask.home.needsOkCount"].replace("{count}", "4") });
    expect(badge).toHaveTextContent("4");
    expect(mocks.waiting).toHaveBeenCalledWith("northwind");
    fireEvent.click(badge);
    expect(await screen.findByRole("link", { name: /Fourth thing/ })).toHaveAttribute("href", "/p/alpha/items/w4#decision");
    expect(screen.getByRole("link", { name: /Release the payment/ })).toHaveAttribute("href", "/p/alpha/actions/7");
    fireEvent.keyDown(document.body, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("link", { name: /Fourth thing/ })).toBeNull());
  });

  it("draws nothing while nothing waits", async () => {
    mocks.waiting.mockResolvedValue({ count: 0, items: [] });
    const { container } = wrap(<WaitingBadge org="northwind" />);
    await waitFor(() => expect(mocks.waiting).toHaveBeenCalled());
    await act(async () => { await mocks.waiting.mock.results[0]!.value; });
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the first question of a discussion", () => {
  const empty = { id: "c1", title: "", agent: "a", agent_version: 1, status: "open", turns: 0, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:00:00Z", messages: [] };
  beforeEach(() => {
    mocks.conversationActions.mockResolvedValue({ items: [] });
    mocks.myAssistants.mockResolvedValue({ items: [] });
    mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
    mocks.streamTurn.mockImplementation(async (_i: string, _t: string, h: Record<string, (x: unknown) => void>) => h.onDone!({ status: "completed" }));
  });
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("is sent once from ?q= and taken out of the address", async () => {
    window.history.replaceState(null, "", "/ask/c1?q=Why%20now%3F");
    wrap(<AskThread id="c1" conversation={empty as never} />);
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn.mock.calls[0]![1]).toBe("Why now?");
    expect(window.location.search).toBe("");
  });

  it("is not sent into a discussion that already has messages", async () => {
    window.history.replaceState(null, "", "/ask/c1?q=Why");
    wrap(<AskThread id="c1" conversation={{ ...empty, messages: [{ role: "user", content: "hi" }] } as never} />);
    await screen.findByLabelText("Message");
    expect(mocks.streamTurn).not.toHaveBeenCalled();
  });
});

describe("the catalogue", () => {
  it("has every suggestion the API can name, in both languages", () => {
    const keys = Object.keys(en).filter((k) => k.startsWith("ask.suggest."));
    expect(keys).toHaveLength(14);
    for (const k of keys) expect(fr[k as keyof typeof fr], k).toBeTruthy();
  });
});
