// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskField } from "@/components/ask/ask-field";
import { DiscussionsAbout } from "@/components/ask/discussions-about";
import { GlobalSearchProvider, isSearchShortcut } from "@/components/search/global-search";
import { setLocale } from "@/lib/i18n";
import { hitHref } from "@/lib/search-api";

/**
 * The console's search (OR-1204-23, ADR 0266): a dialog over the page (no side panel pushing it aside), opened
 * by the top bar's field and Ctrl+K, grouped results, the keyboard, and "Ask the assistant" with the words.
 */

const nav = vi.hoisted(() => ({ pathname: "/p/rec/items/w1", push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: nav.push }), usePathname: () => nav.pathname }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));
const session = vi.hoisted(() => ({ memberships: [] as { org: string; role: string; project_slug?: string | null }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: session.memberships } }) }));

const mocks = vi.hoisted(() => ({ search: vi.fn(), ask: vi.fn(), discussionsAbout: vi.fn() }));
vi.mock("@/lib/search-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/search-api")>();
  return { ...real, searchOrganisation: mocks.search, askInNewDiscussion: mocks.ask };
});
vi.mock("@/lib/ask-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/ask-api")>();
  return { ...real, discussionsAbout: mocks.discussionsAbout };
});

const RESULTS = {
  q: "invoice",
  groups: [
    {
      kind: "work_item",
      more: true,
      items: [{ kind: "work_item", key: "w-7", title: "Invoice rounding", detail: "BIL-7 · doing", project: "billing-api" }],
    },
    { kind: "agent", more: false, items: [{ kind: "agent", key: "invoice-reviewer", title: "Invoice reviewer", detail: null }] },
    { kind: "connector", more: false, items: [{ kind: "connector", key: "invoice-erp", title: "invoice-erp", detail: "mcp · mcp" }] },
  ],
};

function app(page?: React.ReactNode) {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <GlobalSearchProvider>
        <AskField />
        <input aria-label="elsewhere" />
        {page}
      </GlobalSearchProvider>
    </QueryClientProvider>
  );
}

const dialog = () => screen.queryByRole("dialog", { name: "Search" });
const box = () => screen.getByRole("combobox", { name: "Search or ask" });
const selected = () => screen.getAllByRole("option").find((o) => o.getAttribute("aria-selected") === "true");

async function typeAndWait(text: string) {
  fireEvent.change(box(), { target: { value: text } });
  await screen.findByText("Invoice rounding");
}

beforeEach(() => {
  vi.clearAllMocks();
  nav.pathname = "/p/rec/items/w1";
  session.memberships = [];
  mocks.search.mockImplementation(async (_org: string, q: string) => ({ ...RESULTS, q }));
  mocks.ask.mockResolvedValue({ id: "c-new" });
});
afterEach(() => cleanup());

describe("the search dialog", () => {
  it("opens from the top bar's field and with Ctrl+K, over the page, and closes with Escape", async () => {
    render(app());
    expect(dialog()).toBeNull();
    screen.getByTestId("ask-field").focus();
    fireEvent.click(screen.getByTestId("ask-field"));
    expect(dialog()).not.toBeNull();
    expect(dialog()!.getAttribute("aria-modal")).toBe("true");
    // An overlay fixed above the page: nothing of the page moves aside (the side panel padded it).
    expect(screen.getByTestId("global-search-backdrop").className).toContain("fixed inset-0");
    await waitFor(() => expect(document.activeElement).toBe(box()));
    fireEvent.keyDown(box(), { key: "Escape" });
    expect(dialog()).toBeNull();
    // The focus goes back to where it was.
    expect(document.activeElement).toBe(screen.getByTestId("ask-field"));

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(dialog()).not.toBeNull();
  });

  it("opens with Ctrl+K on an Ask page too, leaving the page's own box alone", () => {
    nav.pathname = "/ask/c1";
    render(
      app(
        <div data-testid="composer">
          <textarea aria-label="Message" />
        </div>,
      ),
    );
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), { key: "k", ctrlKey: true });
    expect(dialog()).not.toBeNull();
  });

  it("knows its shortcuts, and a slash typed in a field stays a slash", () => {
    const field = document.createElement("input");
    const shortcut = (init: Partial<KeyboardEvent>) =>
      isSearchShortcut({ key: "k", ctrlKey: false, metaKey: false, altKey: false, isComposing: false, target: document.body, ...init });
    expect(shortcut({ ctrlKey: true })).toBe(true);
    expect(shortcut({ metaKey: true, target: field })).toBe(true);
    expect(shortcut({ key: "/" })).toBe(true);
    expect(shortcut({ key: "/", target: field })).toBe(false);
    expect(shortcut({ key: "k" })).toBe(false);
    expect(shortcut({ ctrlKey: true, isComposing: true })).toBe(false);
  });

  it("groups what the organisation holds, offers the pages that match, and links each result to its page", async () => {
    render(app());
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    await typeAndWait("invoice");
    expect(mocks.search).toHaveBeenLastCalledWith("northwind", "invoice");
    const groups = screen.getAllByRole("group").map((g) => g.getAttribute("aria-label"));
    expect(groups).toEqual(["Ask the assistant", "Work items", "Agents", "Connectors and MCP servers"]);
    expect(screen.getByText("More match: refine the words.")).toBeTruthy();
    fireEvent.click(screen.getByText("Invoice rounding"));
    expect(nav.push).toHaveBeenCalledWith("/p/billing-api/items/w-7");
    expect(dialog()).toBeNull();
  });

  it("names the artifacts found and opens an artifact's own page, whoever it belongs to (S95-16)", async () => {
    mocks.search.mockResolvedValue({
      q: "plan",
      groups: [
        {
          kind: "artifact",
          more: false,
          items: [
            { kind: "artifact", key: "a/1", title: "Launch plan", detail: "slides", layout: "slides" },
            { kind: "artifact", key: "a-2", title: "Hiring plan", detail: "Lea Martin" },
          ],
        },
      ],
    });
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.change(box(), { target: { value: "plan" } });
    const artifacts = await screen.findByRole("group", { name: "Artifacts" });
    expect(within(artifacts).getAllByRole("option").map((line) => line.textContent)).toEqual(["Launch planSlides", "Hiring planLea Martin"]);
    fireEvent.click(within(artifacts).getByText("Hiring plan"));
    expect(nav.push).toHaveBeenLastCalledWith("/artifacts/a-2");
    expect(hitHref({ kind: "artifact", key: "a/1", title: "Launch plan" }, "northwind")).toBe("/artifacts/a%2F1");
  });

  it("names an artifact's layout in the person's language, and leaves a sharer's name as it is (S95-16)", async () => {
    mocks.search.mockResolvedValue({
      q: "plan",
      groups: [
        {
          kind: "artifact",
          more: false,
          items: [
            { kind: "artifact", key: "a-1", title: "Launch plan", detail: "slides", layout: "slides" },
            { kind: "artifact", key: "a-2", title: "Budget plan", detail: "sheet", layout: "sheet" },
            // Shared by people whose names are a layout's word: a name, since the hit gives no layout.
            { kind: "artifact", key: "a-3", title: "Hiring plan", detail: "document", layout: null },
            { kind: "artifact", key: "a-4", title: "Travel plan", detail: "slides" },
          ],
        },
      ],
    });
    setLocale("fr");
    try {
      render(app());
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      fireEvent.change(screen.getByRole("combobox"), { target: { value: "plan" } });
      const artifacts = await screen.findByRole("group", { name: "Artefacts" });
      expect(within(artifacts).getAllByRole("option").map((line) => line.textContent)).toEqual([
        "Launch planDiapositives",
        "Budget planFeuille de calcul", // lang: fr-ok
        "Hiring plandocument",
        "Travel planslides",
      ]);
    } finally {
      act(() => setLocale("en"));
    }
  });

  it("finds the console's pages, the administration's only for its administrators", async () => {
    mocks.search.mockResolvedValue({ q: "members", groups: [] });
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.change(box(), { target: { value: "members" } });
    await screen.findByText("Nothing found. You can still ask the assistant.");
    expect(screen.queryByRole("group", { name: "Pages" })).toBeNull();
    cleanup();

    session.memberships = [{ org: "northwind", role: "org_admin", project_slug: null }];
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.change(box(), { target: { value: "members" } });
    const pages = await screen.findByRole("group", { name: "Pages" });
    fireEvent.click(within(pages).getByText("Members"));
    expect(nav.push).toHaveBeenCalledWith("/admin/members");
  });

  it("moves with the arrows, opens with Enter, and starts on the first result", async () => {
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await typeAndWait("invoice");
    expect(selected()!.textContent).toContain("Invoice rounding");
    expect(box().getAttribute("aria-activedescendant")).toBe(selected()!.id);
    fireEvent.keyDown(box(), { key: "ArrowDown" });
    expect(selected()!.textContent).toContain("Invoice reviewer");
    fireEvent.keyDown(box(), { key: "ArrowUp" });
    fireEvent.keyDown(box(), { key: "ArrowUp" });
    expect(selected()!.textContent).toContain("Ask the assistant");
    fireEvent.keyDown(box(), { key: "ArrowUp" });
    expect(selected()!.textContent).toContain("invoice-erp");
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(nav.push).toHaveBeenCalledWith("/connectors/installed/invoice-erp");
  });

  it("asks the assistant with the words typed, about the page it was opened on, with Ctrl+Enter", async () => {
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await typeAndWait("why is the invoice late?");
    expect(screen.getByText("Ask the assistant: “why is the invoice late?”")).toBeTruthy();
    fireEvent.keyDown(box(), { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/c-new"));
    expect(mocks.ask).toHaveBeenCalledWith("why is the invoice late?", { kind: "work_item", ref: "w1" }, "northwind");
    expect(dialog()).toBeNull();
  });

  it("asks with Enter when nothing is found, and says so when the discussion cannot be opened", async () => {
    mocks.search.mockResolvedValue({ q: "zzz", groups: [] });
    mocks.ask.mockRejectedValue(new Error("refused by the API"));
    nav.pathname = "/agents";
    render(app());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.change(box(), { target: { value: "zzz" } });
    await screen.findByText("Nothing found. You can still ask the assistant.");
    fireEvent.keyDown(box(), { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toBe("refused by the API");
    expect(mocks.ask).toHaveBeenCalledWith("zzz", { kind: "organisation" }, "northwind");
    expect(dialog()).not.toBeNull();
  });
});

describe("asking from the search", () => {
  it("opens a new discussion about the page and hands the question to its page, never in a URL", async () => {
    const { askInNewDiscussion } = await vi.importActual<typeof import("@/lib/search-api")>("@/lib/search-api");
    const { takeHandOver } = await import("@/lib/ask-handoff");
    const urls: string[] = [];
    const bodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        urls.push(url);
        bodies.push(JSON.parse(String(init.body)));
        return new Response(JSON.stringify({ id: "c9" }), { status: 201, headers: { "Content-Type": "application/json" } });
      }),
    );
    try {
      const opened = await askInNewDiscussion("private question?", { kind: "project", ref: "rec" }, "northwind");
      expect(opened.id).toBe("c9");
      expect(urls).toHaveLength(1);
      expect(urls[0]).toMatch(/\/me\/conversations$/);
      expect(bodies[0]).toMatchObject({ org: "northwind", about: { kind: "project" } });
      expect(bodies[0]).not.toHaveProperty("reuse");
      expect(urls.some((u) => u.includes("private"))).toBe(false);
      // The discussion's page takes the question once and sends it as its first turn.
      expect(takeHandOver("c9")).toEqual({ text: "private question?", files: [] });
      expect(takeHandOver("c9")).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("your discussions about this", () => {
  it("opens a discussion on its Ask page, not in a side panel", async () => {
    mocks.discussionsAbout.mockResolvedValue({
      items: [{ id: "c-old", title: "Why late", last_activity_at: "2026-11-10T08:05:00Z" }],
      meta: { has_more: false },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DiscussionsAbout focus={{ kind: "work_item", ref: "w1" }} />
      </QueryClientProvider>,
    );
    expect((await screen.findByText("Why late")).closest("a")!.getAttribute("href")).toBe("/ask/c-old");
  });
});
