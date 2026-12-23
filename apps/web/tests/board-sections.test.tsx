import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BoardPage from "@/app/p/[slug]/board/page";
import { api } from "@/lib/api";
import type { WorkItemDto } from "@/lib/types";

let search = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/p/fon/board",
  useSearchParams: () => search,
}));

const graphs: Record<string, { id: string; display: string; kind?: string; terminal?: boolean }[]> = {
  "fon-support": [
    { id: "inbox", display: "To take", kind: "wait" },
    { id: "diagnosed", display: "Diagnosed" },
    { id: "in_pr", display: "Documentation fix to review", kind: "wait" },
    { id: "awaiting_answer", display: "Diagnosis to review", kind: "wait" },
    { id: "merged", display: "Documentation fixed", terminal: true },
    { id: "answered", display: "Answered by Fondation", terminal: true },
    { id: "handed_back", display: "Handed back to Fondation", terminal: true },
    { id: "needs_human", display: "Needs a Fondation member", kind: "wait" },
  ],
  "fon-access": [
    { id: "inbox", display: "To take", kind: "wait" },
    { id: "awaiting_decision", display: "Access change to apply", kind: "wait" },
    { id: "applied", display: "Applied by Fondation", terminal: true },
  ],
};

vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", currency: "EUR" }], me: null }),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItems: vi.fn(),
      costs: vi.fn().mockResolvedValue({ rows: [], total: { cost_usd: 0, cost_eur: 0 } }),
      workflows: vi.fn().mockResolvedValue([
        { name: "fon-access", version: 1, is_default: false, open_items: 1, description: "Access requests (form 38)." },
        { name: "fon-support", version: 1, is_default: true, open_items: 1 },
      ]),
      workflowNamed: vi.fn((_slug: string, name: string) =>
        Promise.resolve({ name, version: 1, yaml: `name: ${name}`, json: { metadata: {} } }),
      ),
      validateWorkflow: vi.fn((yaml: string) =>
        Promise.resolve({ valid: true, graph: { nodes: graphs[yaml.replace("name: ", "")] ?? [], edges: [] } }),
      ),
      connectors: vi.fn().mockResolvedValue([]),
      createWorkItem: vi.fn(),
    },
  };
});

const params = Object.assign(Promise.resolve({ slug: "fon" }), { status: "fulfilled", value: { slug: "fon" } });

function board() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <BoardPage params={params} />
      </Suspense>
    </QueryClientProvider>,
  );
}

const item = (fields: Partial<WorkItemDto>) =>
  ({ project_slug: "fon", created_at: "2026-11-02T09:22:00Z", totals: {}, ...fields }) as WorkItemDto;

describe("the board shows every workflow of the project (2026-11-02)", () => {
  beforeEach(() => {
    search = new URLSearchParams();
    window.localStorage.clear();
    vi.mocked(api.workItems).mockResolvedValue({
      items: [
        item({ id: "w269", tracker_key: "FON-269", title: "Add a maintainer", state: "answered", workflow_name: "fon-support" }),
        item({
          id: "w270",
          tracker_key: "FON-270",
          title: "Arrival on recrutauto",
          state: "awaiting_decision",
          workflow_name: "fon-access",
        }),
      ],
      meta: { has_more: false },
    });
  });

  it("gives each workflow its own section, the default first, so no ticket looks missing", async () => {
    board();
    const support = await screen.findByRole("region", { name: "fon-support" });
    const access = await screen.findByRole("region", { name: "fon-access" });
    // The default workflow comes first in the page.
    expect(support.compareDocumentPosition(access) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await within(access).findByText("Arrival on recrutauto")).toBeInTheDocument();
    expect(within(support).getByText("Add a maintainer")).toBeInTheDocument();
    expect(within(access).getByText("Access requests (form 38).")).toBeInTheDocument();
    expect(within(access).getByRole("link", { name: "Only this workflow" })).toHaveAttribute(
      "href",
      "/p/fon/board?workflow=fon-access",
    );
  });

  it("hides empty columns until the viewer asks, and remembers the choice", async () => {
    board();
    const support = await screen.findByRole("region", { name: "fon-support" });
    await within(support).findByText("Add a maintainer");
    // Eight states, one ticket: only its column is shown.
    expect(within(support).getAllByRole("region").map((column) => column.getAttribute("aria-label"))).toEqual([
      "Answered by Fondation, 1 ticket",
    ]);
    // 7 hidden in fon-support, 2 in fon-access.
    fireEvent.click(screen.getByRole("button", { name: "Show empty columns (9)" }));
    expect(within(support).getAllByRole("region")).toHaveLength(8);
    expect(window.localStorage.getItem("tranibor.board.show-empty-columns")).toBe("1");
    fireEvent.click(screen.getByRole("button", { name: "Hide empty columns" }));
    expect(within(support).getAllByRole("region")).toHaveLength(1);
  });

  it("shows one workflow only with ?workflow=", async () => {
    search = new URLSearchParams("workflow=fon-access");
    board();
    expect(await screen.findByText("Arrival on recrutauto")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "fon-support" })).toBeNull();
    expect(screen.queryByText("Add a maintainer")).toBeNull();
    expect(screen.queryByRole("link", { name: "Only this workflow" })).toBeNull();
    const switcher = screen.getByRole("navigation", { name: "Board workflow" });
    expect(within(switcher).getByRole("link", { name: /fon-access/ })).toHaveAttribute("aria-current", "page");
    expect(within(switcher).getByRole("link", { name: "All workflows" })).not.toHaveAttribute("aria-current");
  });

  it("names its workflow even when the project has only one (S55-03)", async () => {
    vi.mocked(api.workflows).mockResolvedValueOnce([
      { name: "fon-support", version: 1, is_default: true, open_items: 1 },
    ] as Awaited<ReturnType<typeof api.workflows>>);
    board();
    const switcher = await screen.findByRole("navigation", { name: "Board workflow" });
    expect(within(switcher).getByRole("link", { name: /fon-support/ })).toHaveAttribute("aria-current", "page");
    expect(within(switcher).queryByRole("link", { name: "All workflows" })).toBeNull();
  });

  it("reads every page of tickets, not the first 50 (S55-03)", async () => {
    vi.mocked(api.workItems)
      .mockResolvedValueOnce({
        items: [item({ id: "w1", tracker_key: "FON-1", title: "On the first page", state: "inbox", workflow_name: "fon-access" })],
        meta: { has_more: true, next_cursor: "w1" },
      })
      .mockResolvedValueOnce({
        items: [item({ id: "w2", tracker_key: "FON-2", title: "On the second page", state: "inbox", workflow_name: "fon-access" })],
        meta: { has_more: false },
      });
    board();
    expect(await screen.findByText("On the second page")).toBeInTheDocument();
    expect(screen.getByText("On the first page")).toBeInTheDocument();
    expect(api.workItems).toHaveBeenLastCalledWith("fon", { limit: "200", cursor: "w1" });
    expect(screen.queryByTestId("board-truncated")).toBeNull();
  });

  it("says so when it stopped reading before the end", async () => {
    vi.mocked(api.workItems).mockResolvedValue({
      items: Array.from({ length: 200 }, (_, n) =>
        item({ id: `w${n}`, tracker_key: `FON-${n}`, title: `Ticket ${n}`, state: "inbox", workflow_name: "fon-access" }),
      ),
      meta: { has_more: true, next_cursor: "more" },
    });
    board();
    // A thousand cards: three seconds alone, more than the default five on a loaded runner.
    expect(await screen.findByTestId("board-truncated", undefined, { timeout: 25_000 })).toHaveTextContent(
      "1,000 most recent tickets",
    );
  }, 30_000);
});

describe("an imported ticket on the board (ADR 0216)", () => {
  it("carries the badge on its card, a live one none", async () => {
    search = new URLSearchParams("workflow=fon-access");
    vi.mocked(api.workItems).mockResolvedValue({
      items: [
        item({ id: "w1", tracker_key: "demo:inv-1", title: "Imported card", state: "inbox", workflow_name: "fon-access", imported: true }),
        item({ id: "w2", tracker_key: "FON-2", title: "Live card", state: "inbox", workflow_name: "fon-access" }),
      ],
      meta: { has_more: false },
    });
    board();
    await screen.findByText("Imported card");
    const badges = screen.getAllByTestId("imported-badge");
    expect(badges).toHaveLength(1);
    expect(badges[0]!.parentElement).toHaveTextContent("demo:inv-1");
  });
});

describe("a paused ticket and one never started, on the board (2026-12-16)", () => {
  const task = (requested_at: string) => ({ id: requested_at, kind: "task", requested_at }) as WorkItemDto["pending_request"];
  const ticket = (id: string, title: string, fields: Partial<WorkItemDto> = {}) =>
    item({ id, tracker_key: id, title, state: "inbox", workflow_name: "fon-access", temporal_wf_id: `i-${id}`, ...fields });

  beforeEach(() => {
    search = new URLSearchParams("workflow=fon-access");
    vi.mocked(api.workItems).mockResolvedValue({
      items: [
        ticket("w4", "Held for later", { paused: true, pending_request: task("2026-12-16T09:00:00Z") }),
        ticket("w3", "Asked last", { pending_request: task("2026-12-16T11:00:00Z") }),
        ticket("w2", "Asked first", { pending_request: task("2026-12-16T10:00:00Z") }),
        ticket("w1", "Filed only", { temporal_wf_id: null }),
      ],
      meta: { has_more: false },
    });
  });

  it("counts among the waiting ones only those a person can move, the oldest first", async () => {
    board();
    const waiting = await screen.findByTestId("board-waiting");
    expect(waiting).toHaveTextContent("2 tickets wait for a person");
    expect(within(waiting).getAllByRole("link").map((link) => link.textContent)).toEqual(["Asked first", "Asked last"]);
    expect(await screen.findByTestId("board-count-fon-access")).toHaveTextContent("4 tickets · 2 waiting · 1 paused");
    expect(screen.getByTestId("sum-waiting")).toHaveTextContent("2");
  });

  it("says on the card that it is paused or not started, and puts the paused ones last", async () => {
    board();
    const column = await screen.findByRole("region", { name: "To take, 4 tickets" });
    const cards = [...column.querySelectorAll("[data-card-id]")];
    // In the project's order (ADR 0308 §4, S96-04): by the key's number, the paused ones still last.
    expect(cards.map((card) => card.getAttribute("data-card-id"))).toEqual(["w1", "w2", "w3", "w4"]);
    expect(cards[3]).toHaveTextContent("Paused");
    expect(within(cards[3] as HTMLElement).queryByRole("link", { name: "Do the task" })).toBeNull();
    // Never started and blocked by nothing: ready to start (ADR 0308 §3).
    expect(cards[0]).toHaveTextContent("Ready to start");
    expect(cards[2]).not.toHaveTextContent(/Paused|Not started|Ready to start/);
  });
});

describe("a ticket stopped before it ended in a terminal state", () => {
  it("is not listed as still to take: it sits in a last column named Stopped, with no gesture", async () => {
    search = new URLSearchParams("workflow=fon-access");
    vi.mocked(api.workItems).mockResolvedValue({
      items: [
        item({ id: "w1", tracker_key: "FON-1", title: "Still to take", state: "inbox", workflow_name: "fon-access" }),
        item({
          id: "w2",
          tracker_key: "FON-2",
          title: "Planned twice",
          state: "inbox",
          state_display: "Stopped",
          state_outcome: "cancelled",
          closed_at: "2026-11-02T10:00:00Z",
          paused: true,
          workflow_name: "fon-access",
        }),
      ],
      meta: { has_more: false },
    });
    board();
    const stopped = await screen.findByRole("region", { name: "Stopped, 1 ticket" });
    expect(within(stopped).getByText("Planned twice")).toBeInTheDocument();
    expect(within(stopped).queryByRole("button", { name: "Resume" })).toBeNull();
    const open = screen.getByRole("region", { name: "To take, 1 ticket" });
    expect(within(open).getByText("Still to take")).toBeInTheDocument();
    expect(within(open).queryByText("Planned twice")).toBeNull();
  });
});
