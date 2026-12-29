import { act, cleanup, fireEvent, render, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { columnsFromGraph } from "@/components/workflows/board";
import { BoardSection } from "@/components/workflows/board-section";
import { api, ApiError } from "@/lib/api";
import type { WorkflowGraph, WorkItemDto } from "@/lib/types";

/**
 * A card says where its ticket stands (S96-04, ADR 0308 §3): its open blockers as links, "Ready to start"
 * with a Start button, a pause's reason, who paused it and when with a Resume button, and no cost before a
 * first run. A refused start or resume says the server's sentence on the card.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, action: vi.fn() } };
});

const graph = {
  nodes: [
    { id: "todo", display: "To do", kind: "wait" },
    { id: "doing", display: "Doing", kind: "work" },
  ],
  edges: [],
} as unknown as WorkflowGraph;

const ticket = (n: number, over: Record<string, unknown> = {}): WorkItemDto =>
  ({
    id: `id-${n}`,
    project_slug: "acme-web",
    tracker_key: `PROJ-${n}`,
    title: `Ticket ${n}`,
    state: "todo",
    workflow_name: "delivery",
    temporal_wf_id: `interp-${n}`,
    created_at: `2026-12-17T10:${String(n).padStart(2, "0")}:00Z`,
    totals: { runs: 1, cost_usd: 0.5 },
    ...over,
  }) as unknown as WorkItemDto;

const blocker = (n: number, closed: boolean, project = "acme-web") => ({ id: `id-${n}`, tracker_key: `PROJ-${n}`, project_slug: project, title: `Ticket ${n}`, closed });
const notStarted = { temporal_wf_id: null, totals: { runs: 0, cost_usd: 0 } };

function show(items: WorkItemDto[], onDecided = vi.fn()) {
  const columns = columnsFromGraph(graph, items);
  render(
    <BoardSection
      slug="acme-web"
      alone
      onDecided={onDecided}
      section={{
        name: "delivery",
        version: 1,
        isDefault: true,
        columns,
        hidden: 0,
        total: items.length,
        waiting: 0,
        paused: items.filter((item) => item.paused).length,
      }}
    />,
  );
  return onDecided;
}

const card = (n: number) => document.querySelector(`[data-card-id="id-${n}"]`) as HTMLElement;
const conflict = (detail: string) => new ApiError(409, { title: "State conflict", detail });

beforeEach(() => vi.mocked(api.action).mockReset());
afterEach(cleanup);

describe("a blocked card", () => {
  it("links a blocker of another project to its own project, and names the project", () => {
    show([ticket(20, { ...notStarted, blocked: true, blocked_by: [blocker(12, false), blocker(7, false, "platform-ops")] })]);
    const links = within(within(card(20)).getByTestId("card-blocked")).getAllByRole<HTMLAnchorElement>("link");
    expect(links.map((link) => [link.getAttribute("href"), link.title])).toEqual([
      ["/p/acme-web/items/id-12", "Ticket 12"],
      ["/p/platform-ops/items/id-7", "A work item of the project platform-ops"],
    ]);
  });

  it("names its open blockers as links to their work items, not the closed ones", () => {
    show([
      ticket(20, { ...notStarted, blocked: true, blocked_by: [blocker(12, false), blocker(13, true), blocker(15, false)] }),
    ]);
    const line = within(card(20)).getByTestId("card-blocked");
    expect(line.textContent).toBe("Blocked by PROJ-12, PROJ-15");
    const links = within(line).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/p/acme-web/items/id-12", "/p/acme-web/items/id-15"]);
    expect(within(card(20)).queryByText("Ready to start")).toBeNull();
    expect(within(card(20)).queryByRole("button", { name: "Start" })).toBeNull();
    expect(within(card(20)).getByText("Not started")).toBeTruthy();
  });

  it("says it starts when they close once a start was asked", () => {
    show([ticket(20, { ...notStarted, blocked: true, blocked_by: [blocker(12, false)], start_when_unblocked: true })]);
    expect(within(card(20)).getByTestId("card-blocked").textContent).toBe("Blocked by PROJ-12It starts when they close.");
    // On a line of its own.
    expect(within(card(20)).getByTestId("card-starts-when-unblocked").textContent).toBe("It starts when they close.");
  });

  it("says nothing of blockers when every one is closed", () => {
    show([ticket(20, { blocked_by: [blocker(12, true)] })]);
    expect(within(card(20)).queryByTestId("card-blocked")).toBeNull();
  });
});

describe("a card ready to start", () => {
  it("says Ready to start, and its Start button starts it then re-reads the board", async () => {
    vi.mocked(api.action).mockResolvedValue(undefined);
    const onDecided = show([ticket(16, notStarted)]);
    expect(within(card(16)).getByText("Ready to start")).toBeTruthy();
    expect(within(card(16)).queryByText("Not started")).toBeNull();
    await act(async () => fireEvent.click(within(card(16)).getByRole("button", { name: "Start" })));
    expect(api.action).toHaveBeenCalledWith("id-16", "mark_agent_ready");
    expect(onDecided).toHaveBeenCalledTimes(1);
  });

  it("shows the server's sentence when the start is refused", async () => {
    vi.mocked(api.action).mockRejectedValueOnce(conflict("PROJ-16 waits for PROJ-12, still open"));
    const onDecided = show([ticket(16, notStarted)]);
    await act(async () => fireEvent.click(within(card(16)).getByRole("button", { name: "Start" })));
    expect(within(card(16)).getByRole("alert").textContent).toBe("PROJ-16 waits for PROJ-12, still open");
    expect(onDecided).not.toHaveBeenCalled();
  });
});

describe("a paused card", () => {
  const pause = {
    reason: "held until the finance team answers",
    by: "ada@acme.dev",
    by_name: "Ada Lovelace",
    at: new Date(Date.now() - 3 * 60_000).toISOString(),
  };

  it("shows the pause's reason, who paused it and when", () => {
    show([ticket(18, { paused: true, pause })]);
    const panel = within(card(18)).getByTestId("card-paused");
    expect(panel.textContent).toContain("Paused by Ada Lovelace 3 minutes ago");
    expect(within(panel).getByTestId("card-pause-reason").textContent).toBe("held until the finance team answers");
  });

  it("names the e-mail when there is no display name, and says Paused without a record", () => {
    show([
      ticket(18, { paused: true, pause: { ...pause, by_name: null, reason: null } }),
      ticket(19, { paused: true }),
    ]);
    expect(within(card(18)).getByTestId("card-paused").textContent).toContain("Paused by ada@acme.dev");
    expect(within(card(18)).queryByTestId("card-pause-reason")).toBeNull();
    expect(within(card(19)).getByTestId("card-paused").textContent).toContain("Paused");
  });

  it("resumes with its Resume button, and says the server's refusal", async () => {
    vi.mocked(api.action).mockResolvedValueOnce(undefined);
    const onDecided = show([ticket(18, { paused: true, pause })]);
    await act(async () => fireEvent.click(within(card(18)).getByRole("button", { name: "Resume" })));
    expect(api.action).toHaveBeenCalledWith("id-18", "resume");
    expect(onDecided).toHaveBeenCalledTimes(1);

    vi.mocked(api.action).mockRejectedValueOnce(conflict("PROJ-18 waits for PROJ-12, still open"));
    await act(async () => fireEvent.click(within(card(18)).getByRole("button", { name: "Resume" })));
    expect(within(card(18)).getByRole("alert").textContent).toBe("PROJ-18 waits for PROJ-12, still open");
  });

  it("says it resumes when its blockers close, once a resume was asked", () => {
    show([ticket(18, { paused: true, pause, blocked_by: [blocker(12, false)], start_when_unblocked: true })]);
    expect(within(card(18)).getByTestId("card-blocked").textContent).toContain("It resumes when they close.");
  });
});

describe("a column", () => {
  it("lists its cards in the project's order, the paused ones last", () => {
    show([ticket(29), ticket(18, { paused: true }), ticket(16), ticket(17)]);
    const column = document.getElementById("colonne-delivery-todo")!;
    const order = [...column.querySelectorAll("[data-card-id]")].map((element) => element.getAttribute("data-card-id"));
    expect(order).toEqual(["id-16", "id-17", "id-29", "id-18"]);
  });

  it("shows no cost on a card that never ran, and the cost on one that did", () => {
    show([ticket(16, notStarted), ticket(17)]);
    expect(within(card(16)).queryByText(/US\$|\$/)).toBeNull();
    expect(within(card(17)).getByText(/0\.50/)).toBeTruthy();
  });
});

describe("the board's locales", () => {
  it("has every new message in French as well", async () => {
    const { workflow: en } = await import("@/lib/i18n/messages/workflow.en");
    const { workflow: fr } = await import("@/lib/i18n/messages/workflow.fr");
    for (const key of [
      "workflow.board.blockedBy",
      "workflow.board.startsWhenUnblocked",
      "workflow.board.resumesWhenUnblocked",
      "workflow.board.readyToStart",
      "workflow.board.pausedBy",
      "workflow.board.pausedAt",
    ] as const) {
      expect(en[key]).toBeTruthy();
      expect(fr[key]).not.toBe(en[key]);
    }
  });
});


