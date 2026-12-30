import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BoardPage from "@/app/p/[slug]/board/page";
import { nextToDo, requestWorkflows } from "@/components/workflows/board";
import { BAND_LINES } from "@/components/workflows/next-band";
import { api } from "@/lib/api";
import type { PendingItem, WorkItemDto } from "@/lib/types";

/**
 * The board opens on what to do next, for the person reading it (S96-05, ADR 0308 §5): one band above the
 * workflows lists the requests that wait for them in EVERY workflow of the project (the development workflow's
 * header said "0 waiting" while 15 tasks of another workflow waited for the same person), the tickets ready to
 * start and the failed ones, each a link; an empty band says there is nothing to do.
 */
let search = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/p/fon/board",
  useSearchParams: () => search,
}));

vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", currency: "EUR" }], me: null, chargement: false }),
}));

const graphs: Record<string, { id: string; display: string; kind?: string; terminal?: boolean }[]> = {
  development: [
    { id: "todo", display: "To do", kind: "wait" },
    { id: "doing", display: "Doing" },
    { id: "done", display: "Done", terminal: true },
  ],
  review: [
    { id: "proof", display: "Proof to give", kind: "wait" },
    { id: "accepted", display: "Accepted", terminal: true },
  ],
};

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItems: vi.fn(),
      myPending: vi.fn(),
      costs: vi.fn().mockResolvedValue({ rows: [], total: { cost_usd: 0, cost_eur: 0 } }),
      workflows: vi.fn().mockResolvedValue([
        { name: "development", version: 1, is_default: true },
        { name: "review", version: 1, is_default: false },
      ]),
      workflowNamed: vi.fn((_slug: string, name: string) =>
        Promise.resolve({ name, version: 1, yaml: `name: ${name}`, json: { metadata: {} } }),
      ),
      validateWorkflow: vi.fn((yaml: string) =>
        Promise.resolve({ valid: true, graph: { nodes: graphs[yaml.replace("name: ", "")] ?? [], edges: [] } }),
      ),
      connectors: vi.fn().mockResolvedValue([]),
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

const item = (n: number, fields: Partial<WorkItemDto> = {}) =>
  ({
    id: `w${n}`,
    project_slug: "fon",
    tracker_key: `FON-${n}`,
    title: `Ticket ${n}`,
    state: "todo",
    workflow_name: "development",
    temporal_wf_id: `i-${n}`,
    created_at: `2026-12-17T09:${String(n).padStart(2, "0")}:00Z`,
    totals: {},
    ...fields,
  }) as WorkItemDto;

const request = (id: string, workItem: number, since: string, where: Partial<PendingItem["where"]> = {}): PendingItem =>
  ({
    kind: "human_step",
    id,
    what: `Give the proof of FON-${workItem}`,
    where: { org: "acme", project_slug: "fon", work_item_id: `w${workItem}`, work_item_key: `FON-${workItem}`, ...where },
    since,
    decision: { method: "POST", path: `/work-items/w${workItem}/decisions`, url: "https://console.example/x" },
  }) as PendingItem;

const blocker = (n: number, closed: boolean) => ({ id: `w${n}`, tracker_key: `FON-${n}`, project_slug: "p", title: `Ticket ${n}`, closed });

describe("what to do next, worked out (S96-05)", () => {
  const items = [
    item(29, { temporal_wf_id: null }),
    item(16, { temporal_wf_id: null }),
    item(17, { temporal_wf_id: null, blocked: true, blocked_by: [blocker(16, false)] }),
    item(18, { temporal_wf_id: null, blocked_by: [blocker(12, true)] }),
    item(20, { failure: { activity: "run_stage", message: "boom" } as WorkItemDto["failure"] }),
    item(21, { failure: { activity: "run_stage", message: "boom" } as WorkItemDto["failure"], closed_at: "2026-12-17T11:00:00Z" }),
    item(22, { temporal_wf_id: null, paused: true }),
  ];

  it("lists the ready tickets in the project's order and leaves out the blocked and the paused", () => {
    expect(nextToDo(items, [], "fon", "acme").ready.map((i) => i.tracker_key)).toEqual(["FON-16", "FON-18", "FON-29"]);
  });

  it("lists the failed ones that are still open", () => {
    expect(nextToDo(items, [], "fon", "acme").failed.map((i) => i.tracker_key)).toEqual(["FON-20"]);
  });

  it("keeps the reader's human steps of this project only, the oldest first", () => {
    const pending = [
      request("r2", 30, "2026-12-17T10:00:00Z"),
      request("r1", 31, "2026-12-17T09:00:00Z"),
      request("r3", 32, "2026-12-17T08:00:00Z", { project_slug: "other" }),
      request("r4", 33, "2026-12-17T08:00:00Z", { org: "globex" }),
      { ...request("r5", 34, "2026-12-17T08:00:00Z"), kind: "governed_action" } as PendingItem,
      request("r6", 35, "2026-12-17T08:00:00Z", { work_item_id: null }),
    ];
    expect(nextToDo([], pending, "fon", "acme").requests.map((r) => r.id)).toEqual(["r1", "r2"]);
    // Each request knows its workflow when the board read its work item; the band names them once each.
    const read = nextToDo([item(30, { workflow_name: "review" }), item(31, { workflow_name: "review" })], pending, "fon", "acme");
    expect(read.requests.map((r) => r.workflow)).toEqual(["review", "review"]);
    expect(requestWorkflows(read.requests)).toEqual(["review"]);
    expect(requestWorkflows(nextToDo([], pending, "fon", "acme").requests)).toEqual([]);
    // A qualified slug names its organisation.
    expect(nextToDo([], pending, "globex:fon", "acme").requests.map((r) => r.id)).toEqual(["r4"]);
  });
});

describe("the board's band (S96-05)", () => {
  beforeEach(() => {
    search = new URLSearchParams();
    window.localStorage.clear();
    vi.mocked(api.myPending).mockReset();
  });

  it("lists the requests waiting for the reader in every workflow, the tickets ready to start and the failed ones, each a link", async () => {
    vi.mocked(api.workItems).mockResolvedValue({
      items: [
        item(40, { workflow_name: "review", state: "proof", pending_request: { id: "r40", kind: "task", requested_at: "2026-12-17T09:00:00Z" } as WorkItemDto["pending_request"] }),
        item(41, { workflow_name: "review", state: "proof", pending_request: { id: "r41", kind: "task", requested_at: "2026-12-17T10:00:00Z" } as WorkItemDto["pending_request"] }),
        item(16, { temporal_wf_id: null }),
        item(17, { temporal_wf_id: null, blocked: true, blocked_by: [blocker(16, false)] }),
        item(20, { state: "doing", failure: { activity: "run_stage", message: "boom" } as WorkItemDto["failure"] }),
      ],
      meta: { has_more: false },
    });
    vi.mocked(api.myPending).mockResolvedValue({
      items: [request("r41", 41, "2026-12-17T10:00:00Z"), request("r40", 40, "2026-12-17T09:00:00Z")],
    });
    // The board narrowed to the development workflow: the band still reads the review workflow's requests.
    search = new URLSearchParams("workflow=development");
    board();
    const band = await screen.findByTestId("board-next");
    const requests = within(band).getByTestId("board-next-requests");
    // Where they sit: the development workflow's own counter says 0 waiting, and the band says why (2026-12-17).
    expect(within(requests).getByText("2 requests wait for you, in review")).toBeInTheDocument();
    expect(within(requests).getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["FON-40 Give the proof of FON-40", "/p/fon/items/w40#decision"],
      ["FON-41 Give the proof of FON-41", "/p/fon/items/w41#decision"],
    ]);
    const ready = within(band).getByTestId("board-next-ready");
    expect(ready).toHaveTextContent("1 ticket is ready to start");
    expect(within(ready).getByRole("link")).toHaveAttribute("href", "/p/fon/items/w16");
    const failed = within(band).getByTestId("board-next-failed");
    expect(failed).toHaveTextContent("1 ticket failed");
    expect(within(failed).getByRole("link")).toHaveAttribute("href", "/p/fon/items/w20");
    expect(within(band).queryByTestId("board-next-empty")).toBeNull();
  });

  it("says there is nothing to do when nothing waits for the reader", async () => {
    vi.mocked(api.workItems).mockResolvedValue({ items: [item(16, { state: "doing" })], meta: { has_more: false } });
    vi.mocked(api.myPending).mockResolvedValue({ items: [] });
    board();
    const band = await screen.findByTestId("board-next");
    expect(within(band).getByTestId("board-next-empty")).toHaveTextContent(
      "Nothing to do here: no request waits for you, no ticket is ready to start, none failed.",
    );
  });

  it("says the reader's requests could not be read rather than that nothing waits", async () => {
    vi.mocked(api.workItems).mockResolvedValue({ items: [item(16, { state: "doing" })], meta: { has_more: false } });
    vi.mocked(api.myPending).mockRejectedValue(new Error("refused"));
    board();
    const band = await screen.findByTestId("board-next");
    expect(within(band).queryByTestId("board-next-empty")).toBeNull();
    expect(within(band).getByTestId("board-next-requests")).toHaveTextContent("What waits for you could not be read.");
  });

  it("lists a few lines of a long group and says how many more", async () => {
    const many = Array.from({ length: BAND_LINES + 3 }, (_, index) => item(index + 1, { temporal_wf_id: null }));
    vi.mocked(api.workItems).mockResolvedValue({ items: many, meta: { has_more: false } });
    vi.mocked(api.myPending).mockResolvedValue({ items: [] });
    board();
    const ready = await screen.findByTestId("board-next-ready");
    expect(ready).toHaveTextContent(`${BAND_LINES + 3} tickets are ready to start`);
    expect(within(ready).getAllByRole("link")).toHaveLength(BAND_LINES);
    expect(within(ready).getAllByRole("link")[0]).toHaveTextContent("FON-1 Ticket 1");
    expect(ready).toHaveTextContent("and 3 more");
  });
});
