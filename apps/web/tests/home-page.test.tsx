// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AskPage from "@/app/ask/page";
import HomePage from "@/app/page";
import { mergePickUp } from "@/components/home/pick-up";
import { takeHandOver } from "@/lib/ask-handoff";
import { en } from "@/lib/i18n/en";
import { recordRecent, type Recent } from "@/lib/recents";
import { setCurrentOrg } from "@/lib/api";
import { unsent } from "@/lib/unsent";

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: nav.push }), usePathname: () => "/" }));

const session = vi.hoisted(() => ({ me: { id: "u1", display_name: "Ada Lovelace", given_name: "Ada", email: "ada@acme.test", memberships: [] } as Record<string, unknown> | null }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: session.me }) }));

const opening = vi.hoisted(() => ({ openDiscussion: vi.fn() }));
vi.mock("@/lib/ask-api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/ask-api")>()), openDiscussion: opening.openDiscussion }));

const mocks = vi.hoisted(() => ({
  waiting: vi.fn(),
  suggestions: vi.fn(),
  myConversations: vi.fn(),
  updateConversation: vi.fn(),
  myArtifacts: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});
const apiMocks = vi.hoisted(() => ({ activity: vi.fn(), projects: vi.fn(), allProjects: vi.fn(), knowledgeBases: vi.fn() }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...apiMocks } };
});

const ago = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();
const talk = (id: string, title: string, hours: number, over: Record<string, unknown> = {}) => ({
  id, title, agent: "ask", agent_version: 1, status: "open", turns: 1, cost_usd: 0, created_at: ago(hours), last_activity_at: ago(hours), ...over,
});
const waitingItem = (id: string, what: string, path: string) => ({ kind: "decision", source: "human_step", id, what, where: {}, since: ago(48), due_at: null, open_path: path });

function wrap(ui: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
  session.me = { id: "u1", display_name: "Ada Lovelace", given_name: "Ada", email: "ada@acme.test", memberships: [] };
  mocks.waiting.mockResolvedValue({ count: 0, items: [] });
  mocks.suggestions.mockResolvedValue({ about: "organisation", items: [{ key: "decisions_waiting", params: { count: 3 } }] });
  mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.myArtifacts.mockResolvedValue({ items: [], meta: { has_more: false } });
  apiMocks.activity.mockResolvedValue({ in_flight: [], finished: [] });
  apiMocks.projects.mockResolvedValue({ items: [], meta: { has_more: false } });
  // Every page is the first page here: the same rows.
  apiMocks.allProjects.mockImplementation(async () => (await apiMocks.projects()).items);
  apiMocks.knowledgeBases.mockResolvedValue([]);
  opening.openDiscussion.mockResolvedValue({ id: "c1" });
});
afterEach(() => window.localStorage.clear());

/** Records a visit the way a resource's page does (main's per-person store, OR-1205-02). */
function visit(entry: Recent) {
  recordRecent({ person: "u1", org: "northwind" }, entry);
}

describe("the home: greeting and summary", () => {
  it("has one h1 greeting the person by first name", async () => {
    wrap(<HomePage />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Hello, Ada.");
    await screen.findByTestId("home-summary");
  });

  it("says how many agents work, and leaves what waits to the band: its number is said once", async () => {
    mocks.waiting.mockResolvedValue({ count: 2, items: [waitingItem("a", "A", "/inbox")] });
    apiMocks.activity.mockResolvedValue({ in_flight: [{}, {}, {}], finished: [] });
    wrap(<HomePage />);
    await waitFor(() => expect(screen.getByTestId("home-summary")).toHaveTextContent(/^3 agents working now$/));
    const band = await screen.findByTestId("needs-ok-band");
    expect(within(band).getByRole("link", { name: "See all (2)" })).toBeInTheDocument();
    expect(screen.queryByText(/wait(s)? for your OK/)).toBeNull();
  });

  it("does not claim all is quiet while something waits and no agent works", async () => {
    mocks.waiting.mockResolvedValue({ count: 1, items: [waitingItem("a", "A", "/inbox")] });
    wrap(<HomePage />);
    await screen.findByTestId("needs-ok-band");
    await waitFor(() => expect(apiMocks.activity).toHaveBeenCalled());
    expect(screen.getByTestId("home-summary")).toBeEmptyDOMElement();
  });

  it("says all is quiet when nothing waits and no agent works", async () => {
    wrap(<HomePage />);
    await waitFor(() => expect(screen.getByTestId("home-summary")).toHaveTextContent(en["home.summary.quiet"]));
  });

  it("omits the zero parts", async () => {
    apiMocks.activity.mockResolvedValue({ in_flight: [{}], finished: [] });
    wrap(<HomePage />);
    await waitFor(() => expect(screen.getByTestId("home-summary")).toHaveTextContent(/^1 agent working now$/));
  });
});

describe("the needs-your-OK band", () => {
  it("is absent when nothing waits", async () => {
    wrap(<HomePage />);
    await screen.findByTestId("home-summary");
    expect(screen.queryByTestId("needs-ok-band")).toBeNull();
  });

  it("draws nothing, and does not break the page, on a reply that counts but lists nothing", async () => {
    mocks.waiting.mockResolvedValue({ count: 3 });
    wrap(<HomePage />);
    await screen.findByTestId("home-summary");
    expect(screen.queryByTestId("needs-ok-band")).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  it("shows up to three cards that open their place, and a link to the whole inbox", async () => {
    mocks.waiting.mockResolvedValue({
      count: 5,
      items: [waitingItem("a", "Approve the rate change", "/p/alpha/items/w1#decision"), waitingItem("b", "Release the payment", "/p/alpha/actions/7"), waitingItem("c", "Third thing", "/ask/c9"), waitingItem("d", "Fourth thing", "/ask/c10")],
    });
    wrap(<HomePage />);
    const band = await screen.findByTestId("needs-ok-band");
    expect(within(band).getByRole("heading", { level: 2, name: en["ask.home.needsOk"] })).toBeInTheDocument();
    expect(within(band).getByRole("link", { name: /Approve the rate change/ })).toHaveAttribute("href", "/p/alpha/items/w1#decision");
    expect(within(band).getByText("Third thing")).toBeInTheDocument();
    expect(within(band).queryByText("Fourth thing")).toBeNull();
    expect(within(band).getByRole("link", { name: "See all (5)" })).toHaveAttribute("href", "/inbox");
  });
});

describe("the item a waiting card is about", () => {
  it("shows the work item's key and its project, and nothing where the item has none", async () => {
    mocks.waiting.mockResolvedValue({
      count: 2,
      items: [
        { ...waitingItem("a", "Approve the rate change", "/p/acme-billing/items/w1"), where: { org: "northwind", project_slug: "acme-billing", work_item_key: "REC-14" } },
        waitingItem("b", "Confirm the change", "/ask/c9"),
      ],
    });
    wrap(<HomePage />);
    const band = await screen.findByTestId("needs-ok-band");
    const card = within(band).getByRole("link", { name: /Approve the rate change/ });
    expect(within(card).getByText("REC-14")).toBeInTheDocument();
    expect(within(card).getByText("acme-billing")).toHaveClass("truncate");
    expect(within(band).getAllByTestId("needs-ok-where")).toHaveLength(1);
  });
});

describe("pick up where you left off", () => {
  it("merges discussions and visits in time order", () => {
    const merged = mergePickUp(
      [talk("d1", "Old talk", 30) as never, talk("d2", "Fresh talk", 1, { pinned: true, needs_ok: true, scope_name: "Alpha" }) as never],
      [
        { kind: "project", href: "/p/alpha", name: "Alpha", at: ago(5) },
        { kind: "knowledge", href: "/knowledge/handbook", name: "Handbook", at: ago(10) },
      ],
      "all",
      "New discussion",
    );
    expect(merged.map((m) => m.key)).toEqual(["discussion:d2", "project:/p/alpha", "knowledge:/knowledge/handbook", "discussion:d1"]);
    expect(merged[0]).toMatchObject({ href: "/ask/d2", needsOk: true, pinned: true, context: "Alpha" });
    expect(merged[1]!.href).toBe("/p/alpha");
    expect(merged[2]!.href).toBe("/knowledge/handbook");
  });

  it("shows agents, skills and assistants under All only, and a visit without a time last", () => {
    const visits: Recent[] = [
      { kind: "agent", href: "/agents/reviewer", name: "Reviewer", at: ago(2) },
      { kind: "skill", href: "/skills/pdf", name: "pdf" },
    ];
    const all = mergePickUp([talk("d1", "Talk", 5) as never], visits, "all", "x");
    expect(all.map((m) => m.key)).toEqual(["agent:/agents/reviewer", "discussion:d1", "skill:/skills/pdf"]);
    expect(all[2]!.at).toBeNull();
    expect(mergePickUp([], visits, "project", "x")).toEqual([]);
  });

  it("keeps six at most", () => {
    const many = Array.from({ length: 9 }, (_, i) => talk(`d${i}`, `T${i}`, i + 1) as never);
    expect(mergePickUp(many, [], "all", "x")).toHaveLength(6);
  });

  it("renders the merge and narrows it with the filter chips", async () => {
    mocks.myConversations.mockResolvedValue({ items: [talk("d1", "Quarterly plan", 2, { needs_ok: true, pinned: true })], meta: { has_more: false } });
    visit({ kind: "knowledge", href: "/knowledge/handbook", name: "Handbook", at: ago(3) });
    visit({ kind: "project", href: "/p/alpha", name: "Alpha", at: ago(1) });
    apiMocks.projects.mockResolvedValue({ items: [{ id: "1", slug: "alpha", name: "Alpha", org: "northwind", status: "active" }], meta: { has_more: false } });
    wrap(<HomePage />);
    const list = await screen.findByTestId("pick-up-list");
    await waitFor(() => expect(within(list).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/p/alpha", "/ask/d1", "/knowledge/handbook"]));
    expect(within(list).getByText("Pinned")).toBeInTheDocument();
    expect(within(list).getByText("Needs OK")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All", pressed: true })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: en["ask.discussions"], pressed: false }));
    expect(screen.getByRole("button", { name: en["ask.discussions"], pressed: true })).toBeInTheDocument();
    expect(within(screen.getByTestId("pick-up-list")).getAllByRole("link")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Knowledge", pressed: false }));
    expect(within(screen.getByTestId("pick-up-list")).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/knowledge/handbook"]);
  });

  it("reads a discussions reply without its list as no discussion", async () => {
    mocks.myConversations.mockResolvedValue({});
    wrap(<HomePage />);
    expect(await screen.findByText("Nothing to pick up yet")).toBeInTheDocument();
  });

  it("has a designed empty state for a brand-new person", async () => {
    wrap(<HomePage />);
    expect(await screen.findByText("Nothing to pick up yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Browse projects" })).toHaveAttribute("href", "/projects");
    expect(screen.queryByRole("button", { name: "Projects" })).toBeNull();
  });
});

describe("the three columns", () => {
  it("lists discussions, projects (visited first) and knowledge (filled from the bases), each with an All link", async () => {
    mocks.myConversations.mockResolvedValue({ items: [talk("d1", "Quarterly plan", 2)], meta: { has_more: false } });
    apiMocks.projects.mockResolvedValue({
      items: [
        { id: "1", slug: "alpha", name: "Alpha", org: "northwind", status: "active", stats: { active_work_items: 2 } },
        { id: "2", slug: "beta", name: "Beta", org: "northwind", status: "active", stats: { active_work_items: 0 } },
      ],
      meta: { has_more: false },
    });
    apiMocks.knowledgeBases.mockResolvedValue([{ slug: "handbook", name: "Handbook", document_count: 4 }]);
    visit({ kind: "project", href: "/p/beta", name: "Beta" });
    wrap(<HomePage />);
    const projects = (await screen.findByRole("heading", { level: 2, name: "Projects" })).closest("section")!;
    await waitFor(() => expect(within(projects).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/projects", "/p/beta", "/p/alpha"]));
    const knowledge = screen.getByRole("heading", { level: 2, name: "Knowledge" }).closest("section")!;
    await waitFor(() => expect(within(knowledge).getByRole("link", { name: /Handbook/ })).toHaveAttribute("href", "/knowledge/handbook"));
    const talks = screen.getByRole("heading", { level: 2, name: en["ask.discussions"] }).closest("section")!;
    expect(within(talks).getAllByRole("link")[0]).toHaveAttribute("href", "/ask");
    expect(within(talks).getByText("Quarterly plan")).toBeInTheDocument();
  });

  it("leaves archived projects out of the Projects column and Pick up, even when opened lately", async () => {
    apiMocks.projects.mockResolvedValue({
      items: [
        { id: "1", slug: "alpha", name: "Alpha", org: "northwind", status: "active" },
        { id: "2", slug: "probe", name: "Probe", org: "northwind", status: "archived" },
      ],
      meta: { has_more: false },
    });
    visit({ kind: "project", href: "/p/alpha", name: "Alpha" });
    visit({ kind: "project", href: "/p/probe", name: "Probe" });
    wrap(<HomePage />);
    const projects = (await screen.findByRole("heading", { level: 2, name: "Projects" })).closest("section")!;
    await waitFor(() => expect(within(projects).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/projects", "/p/alpha"]));
    await waitFor(() => expect(document.querySelectorAll('a[href="/p/probe"]')).toHaveLength(0));
    expect(document.querySelectorAll('a[href="/p/alpha"]').length).toBeGreaterThan(1);
  });

  it("says when a read failed", async () => {
    apiMocks.projects.mockRejectedValue(new Error("projects down"));
    wrap(<HomePage />);
    expect(await screen.findByText(/projects down/)).toBeInTheDocument();
  });
});

describe("asking from the home", () => {
  it("opens a discussion about everything and goes to it with the question handed over", async () => {
    wrap(<HomePage />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Why now?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/c1"));
    expect(opening.openDiscussion).toHaveBeenCalledWith({ kind: "organisation" }, { org: "northwind" });
    expect(takeHandOver("c1")).toMatchObject({ text: "Why now?" });
  });

  it("opens one about the chosen project through the scope chip", async () => {
    apiMocks.projects.mockResolvedValue({ items: [{ id: "1", slug: "alpha", name: "Alpha", org: "northwind", status: "active" }], meta: { has_more: false } });
    wrap(<HomePage />);
    const chip = within(screen.getByTestId("scope-chip")).getByRole("combobox");
    await waitFor(() => expect(within(chip).getAllByRole("option")).toHaveLength(2));
    fireEvent.change(chip, { target: { value: "alpha" } });
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Status?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(nav.push).toHaveBeenCalled());
    expect(opening.openDiscussion).toHaveBeenCalledWith({ kind: "project", ref: "alpha" }, { org: "northwind" });
  });

  it("gives the project selector a control's corners, so a square theme squares it (ADR 0210)", () => {
    wrap(<HomePage />);
    const chip = within(screen.getByTestId("scope-chip")).getByRole("combobox");
    expect(chip.className).not.toContain("rounded-pill");
    expect(chip.className).toMatch(/(^|\s)rounded(\s|$)/);
  });

  const waitingChip = () => screen.findByRole("button", { name: en["ask.suggest.decisions_waiting"].replace("{count}", "3") });
  const sentence = en["ask.suggest.decisions_waiting"].replace("{count}", "3");

  it("fills the box with a chosen suggestion, cursor at its end, and sends nothing (ADR 0361 §3)", async () => {
    wrap(<HomePage />);
    fireEvent.click(await waitingChip());
    const box = screen.getByRole<HTMLTextAreaElement>("textbox");
    expect(box).toHaveValue(sentence);
    expect(box).toHaveFocus();
    expect(box.selectionStart).toBe(sentence.length);
    expect(opening.openDiscussion).not.toHaveBeenCalled();
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("never destroys what was typed: a suggestion goes on a new line, and only an untouched one is replaced", async () => {
    mocks.suggestions.mockResolvedValue({ about: "organisation", items: [{ key: "decisions_waiting", params: { count: 3 } }, { key: "changed_everywhere", params: {} }] });
    wrap(<HomePage />);
    const first = await waitingChip();
    const second = screen.getByRole("button", { name: en["ask.suggest.changed_everywhere"] });
    const box = screen.getByRole<HTMLTextAreaElement>("textbox");
    // Empty, then an untouched suggestion: replaced.
    fireEvent.click(first);
    fireEvent.click(second);
    expect(box).toHaveValue(en["ask.suggest.changed_everywhere"]);
    // A suggestion the person edited is theirs.
    fireEvent.change(box, { target: { value: "About billing: " } });
    fireEvent.click(first);
    expect(box).toHaveValue(`About billing:\n${sentence}`);
    expect(box.selectionStart).toBe(box.value.length);
    fireEvent.click(second);
    expect(box).toHaveValue(`About billing:\n${sentence}\n${en["ask.suggest.changed_everywhere"]}`);
  });

  it("asks for the suggestions of the chosen scope", async () => {
    // As the session does once it knows the organisation: the scope is named `org:project`.
    setCurrentOrg("northwind");
    apiMocks.projects.mockResolvedValue({ items: [{ id: "1", slug: "alpha", name: "Alpha", org: "northwind", status: "active" }], meta: { has_more: false } });
    mocks.suggestions.mockImplementation(async ({ about }: { about?: string }) =>
      about ? { about: "project", items: [{ key: "status_update", params: { project: "Alpha" } }] } : { about: "organisation", items: [{ key: "changed_everywhere", params: {} }] },
    );
    wrap(<HomePage />);
    await screen.findByRole("button", { name: en["ask.suggest.changed_everywhere"] });
    expect(mocks.suggestions).toHaveBeenLastCalledWith({ org: "northwind" });
    const chip = within(screen.getByTestId("scope-chip")).getByRole("combobox");
    await waitFor(() => expect(within(chip).getAllByRole("option")).toHaveLength(2));
    fireEvent.change(chip, { target: { value: "alpha" } });
    expect(await screen.findByRole("button", { name: en["ask.suggest.status_update"].replace("{project}", "Alpha") })).toBeInTheDocument();
    expect(mocks.suggestions).toHaveBeenLastCalledWith({ org: "northwind", about: "northwind:alpha" });
    expect(screen.queryByRole("button", { name: en["ask.suggest.changed_everywhere"] })).toBeNull();
  });

  it("keeps an unsent text for the tab, apart from the /ask box, until it is sent", async () => {
    const first = wrap(<HomePage />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "half a thought" } });
    first.unmount();
    const ask = wrap(<AskPage />);
    expect(screen.getByRole("textbox")).toHaveValue("");
    ask.unmount();
    const back = wrap(<HomePage />);
    const box = screen.getByRole<HTMLTextAreaElement>("textbox");
    expect(box).toHaveValue("half a thought");
    expect(box.selectionStart).toBe(box.value.length);
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/c1"));
    await waitFor(() => expect(window.sessionStorage.length).toBe(0));
    back.unmount();
    wrap(<HomePage />);
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("keeps the text in the box, and for the tab, while the discussion opens and when it cannot", async () => {
    let fail: (cause: Error) => void = () => undefined;
    opening.openDiscussion.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
    wrap(<HomePage />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Again" } });
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box).toHaveValue("Again");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    fail(new Error("boom"));
    expect(await screen.findByText(en["ask.home.openFailed"])).toBeInTheDocument();
    expect(box).toHaveValue("Again");
    expect(opening.openDiscussion).toHaveBeenCalledTimes(1);
    expect(unsent("start.home:northwind")).toBe("Again");
  });

  it("has the Research switch: the hand-over then says to start a research job", async () => {
    wrap(<HomePage />);
    fireEvent.click(screen.getByTestId("plus-menu"));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Research" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Benchmark" } });
    fireEvent.click(screen.getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/c1"));
    expect(takeHandOver("c1")).toEqual({ text: "Benchmark", files: [], research: true });
  });

  it("says so when the discussion cannot be opened, and goes nowhere", async () => {
    opening.openDiscussion.mockRejectedValueOnce(new Error("boom"));
    wrap(<HomePage />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "Again" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText(en["ask.home.openFailed"])).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
  });
});

describe("the home: the person's automations (S108-04)", () => {
  const automation = (id: string, title: string, schedule: Record<string, unknown> = {}) => ({
    id,
    name: title.toLowerCase(),
    title,
    schedule: { cron: "0 7 * * 1", timezone: "UTC", state: "on", next_run_at: "2026-12-28T07:00:00Z", last_run_state: "succeeded", attention: null, ...schedule },
  });
  const listed = (...items: unknown[]) => ({ items, meta: { has_more: false } });
  const block = () => screen.queryByRole("region", { name: "Automations" });

  it("shows at most five, those that ask something first, then the next to run", async () => {
    mocks.myArtifacts.mockResolvedValue(
      listed(
        automation("late", "Late", { next_run_at: "2026-12-31T07:00:00Z" }),
        automation("soon", "Soon", { next_run_at: "2026-12-24T07:00:00Z" }),
        automation("b", "Bravo", { next_run_at: "2026-12-25T07:00:00Z" }),
        automation("c", "Charlie", { next_run_at: "2026-12-26T07:00:00Z" }),
        automation("d", "Delta", { next_run_at: "2026-12-27T07:00:00Z" }),
        automation("asks", "Asks", { state: "stopped", next_run_at: null, last_run_state: "failed", attention: "stopped" }),
      ),
    );
    wrap(<HomePage />);
    const section = await screen.findByRole("region", { name: "Automations" });
    expect(mocks.myArtifacts).toHaveBeenCalledTimes(1);
    expect(mocks.myArtifacts).toHaveBeenCalledWith({ scheduled: true, limit: 25 });
    const links = within(section).getAllByRole("listitem").map((item) => within(item).getByRole("link"));
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/artifacts/asks", "/artifacts/soon", "/artifacts/b", "/artifacts/c", "/artifacts/d"]);
    expect(links[0]).toHaveTextContent("Stopped");
    expect(links[0]).toHaveTextContent("Last run: Failed");
    expect(links[0]).toHaveTextContent("It stopped. Open it to see why, then set it again.");
    expect(links[1]).toHaveTextContent("Next: Thursday 24 December at 07:00");
    expect(links[1]).toHaveTextContent("Last run: Succeeded");
    expect(within(section).getByRole("link", { name: "See all: Automations" })).toHaveAttribute("href", "/artifacts?tab=automations");
  });

  it("is absent when the person has none", async () => {
    wrap(<HomePage />);
    await waitFor(() => expect(mocks.myArtifacts).toHaveBeenCalled());
    await screen.findByRole("region", { name: "Projects" });
    expect(block()).not.toBeInTheDocument();
  });

  it("is absent, with no error on the home, when the read fails", async () => {
    mocks.myArtifacts.mockRejectedValue(new Error("the list is down"));
    wrap(<HomePage />);
    await waitFor(() => expect(mocks.myArtifacts).toHaveBeenCalled());
    await screen.findByRole("region", { name: "Projects" });
    expect(block()).not.toBeInTheDocument();
    expect(screen.queryByText("the list is down")).not.toBeInTheDocument();
  });
});
