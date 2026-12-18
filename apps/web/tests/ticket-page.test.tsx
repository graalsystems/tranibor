import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import WorkItemPage from "@/app/p/[slug]/items/[id]/page";
import { api } from "@/lib/api";
import type { WorkflowDef, WorkItemDto } from "@/lib/types";
import { journeyInProgress } from "@/mocks/journey";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/p/billing-api/items/w1",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItem: vi.fn(),
      timeline: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      handOffs: vi.fn().mockResolvedValue([]),
      runs: vi.fn().mockResolvedValue([]),
      connectors: vi.fn().mockResolvedValue([]),
      artifacts: vi.fn().mockResolvedValue([]),
      journey: vi.fn(),
      workflowNamed: vi.fn(),
      action: vi.fn(),
    },
  };
});
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));

// React reads `status`/`value` on an already-settled promise and renders at once, without suspending.
const params = Object.assign(Promise.resolve({ slug: "billing-api", id: "w1" }), {
  status: "fulfilled",
  value: { slug: "billing-api", id: "w1" },
});

const item = {
  id: "w1",
  project_slug: "billing-api",
  tracker_key: "OPS-7",
  title: "Database down in eu-west",
  state: "triage",
  workflow_name: "hotfix",
  workflow_version: 2,
  created_at: "2026-11-03T10:00:00Z",
  totals: {},
  fields: { incident_id: "INC-42", severity: "sev1" },
} as unknown as WorkItemDto;

const hotfix = {
  name: "hotfix",
  version: 2,
  yaml: "",
  json: {
    metadata: {
      name: "hotfix",
      inputs: {
        type: "object",
        properties: { incident_id: { type: "string", title: "incident number" }, severity: { type: "string" } },
      },
    },
  },
} as unknown as WorkflowDef;

function ticket() {
  vi.mocked(api.workItem).mockResolvedValue(item);
  vi.mocked(api.journey).mockResolvedValue(journeyInProgress(Date.parse("2026-11-04T12:00:00Z")));
  vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <WorkItemPage params={params} />
      </Suspense>
    </QueryClientProvider>,
  );
}

describe("a ticket's page, finished (S55-14)", () => {
  it("starts a ticket filed without being started, after a confirmation", async () => {
    // A workflow that takes files is filed, given them, then started (ADR 0201 §7): the page is where
    // a person starts it, and it had no gesture for that.
    vi.mocked(api.workItem).mockResolvedValue({ ...item, state: "received", state_display: "Offers received" });
    vi.mocked(api.journey).mockResolvedValue({
      work_item_id: "w1", state: "received", closed: false, graph: { nodes: [], edges: [] }, process: [], moves: [], steps: [],
    } as never);
    vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
    vi.mocked(api.action).mockResolvedValue(undefined as never);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <WorkItemPage params={params} />
        </Suspense>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Not started")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    await waitFor(() => expect(api.action).toHaveBeenCalledWith("w1", "mark_agent_ready"));
  });

  it("starts again a ticket a person stopped on the way, and offers no pause or stop on it", async () => {
    // LEARNING-72 (2026-12-18): stopped while its specification waited for approval, its page said
    // "Done" in green, offered Pause and Stop, and nothing to approve or to start it again.
    vi.mocked(api.workItem).mockResolvedValue({
      ...item, state: "awaiting_spec_approval", state_display: "Spec to approve", closed_at: "2026-12-17T20:54:42Z",
    });
    vi.mocked(api.journey).mockResolvedValue({
      work_item_id: "w1", state: "awaiting_spec_approval", closed: true, graph: { nodes: [], edges: [] }, process: [], moves: [], steps: [],
    } as never);
    vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
    vi.mocked(api.action).mockResolvedValue(undefined as never);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <WorkItemPage params={params} />
        </Suspense>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Stopped")).toBeTruthy();
    expect(screen.queryByText("Done")).toBeNull();
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start again" }));
    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    await waitFor(() => expect(api.action).toHaveBeenCalledWith("w1", "mark_agent_ready"));
  });

  it("labels the request's fields with the titles its workflow declares", async () => {
    ticket();
    const fields = await screen.findByLabelText("Fields of the request");
    expect(await within(fields).findByText("Incident number")).toBeInTheDocument();
    expect(fields).not.toHaveTextContent("Incident id");
    // A field the workflow gives no title keeps its name, humanised.
    expect(within(fields).getByText("Severity")).toBeInTheDocument();
    expect(api.workflowNamed).toHaveBeenCalledWith("billing-api", "hotfix");
  });

  it("keeps the replay player folded in the journey card", async () => {
    ticket();
    const player = await screen.findByRole("toolbar", { name: "Replay the journey" });
    const fold = player.closest("details");
    expect(fold).not.toBeNull();
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold!).getByText("Replay this ticket")).toBeInTheDocument();
  });

  it("shows a ticket's size and risk in its facts, in words, whatever its workflow declares (ADR 0129)", async () => {
    vi.mocked(api.workItem).mockResolvedValue({ ...item, size: "M", risk: "high" });
    vi.mocked(api.journey).mockResolvedValue(journeyInProgress(Date.parse("2026-11-04T12:00:00Z")));
    vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <WorkItemPage params={params} />
        </Suspense>
      </QueryClientProvider>,
    );
    const facts = await screen.findByTestId("ticket-facts");
    const risk = within(facts).getByTestId("ticket-risk");
    expect(risk).toHaveTextContent("High");
    expect(risk.className).toContain("failed");
    const size = within(facts).getByTestId("ticket-size");
    expect(size).toHaveTextContent("M");
    expect(size).toHaveAccessibleName("M, 2 of 4");
    expect(size.className).not.toContain("failed");
  });

  it("names no size or risk a ticket does not have", async () => {
    ticket();
    const facts = await screen.findByTestId("ticket-facts");
    expect(within(facts).queryByTestId("ticket-size")).toBeNull();
    expect(within(facts).queryByText("Risk")).toBeNull();
  });

  it("reads the timeline a page at a time: More asks for the next page by its cursor (ADR 0206)", async () => {
    const entry = (title: string) => ({ ts: "2026-11-03T10:00:00Z", title, actor_kind: "system" });
    vi.mocked(api.timeline)
      .mockResolvedValueOnce({ items: [entry("first moment")], meta: { has_more: true, next_cursor: "c1" } } as never)
      .mockResolvedValueOnce({ items: [entry("second moment")], meta: { has_more: false, next_cursor: null } } as never);
    ticket();
    expect(await screen.findByText("first moment")).toBeInTheDocument();
    expect(screen.queryByText("second moment")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "More" }));
    expect(await screen.findByText("second moment")).toBeInTheDocument();
    expect(screen.getByText("first moment")).toBeInTheDocument();
    expect(vi.mocked(api.timeline).mock.calls.at(-1)?.[1]).toMatchObject({ cursor: "c1" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "More" })).toBeNull());
  });
});

describe("an imported ticket's page (ADR 0216)", () => {
  const imported = {
    ...item,
    imported: true,
    pending_request: {
      id: "r1",
      work_item_id: "w1",
      kind: "approval",
      payload: { summary: "Approve the specification?", imported: true },
      requested_at: "2026-11-05T09:40:00Z",
    },
  } as unknown as WorkItemDto;
  const run = { id: "run1", status: "succeeded", stage_role: "implement", attempt: 1, cost_usd: 0.5, imported: true };

  it("marks the ticket, its runs and its waiting request as imported", async () => {
    vi.mocked(api.workItem).mockResolvedValue(imported);
    vi.mocked(api.runs).mockResolvedValue([run] as never);
    vi.mocked(api.journey).mockResolvedValue(journeyInProgress(Date.parse("2026-11-04T12:00:00Z")));
    vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <WorkItemPage params={params} />
        </Suspense>
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId("imported-decision")).toHaveTextContent("nothing is written outside");
    await waitFor(() => expect(screen.getAllByTestId("imported-badge")).toHaveLength(2));
    const runRow = (await screen.findByRole("link", { name: "implement · 1" })).closest("tr")!;
    expect(within(runRow).getByTestId("imported-badge")).toHaveTextContent("Imported");
    vi.mocked(api.runs).mockResolvedValue([]);
  });

  it("says nothing of an import on a live ticket", async () => {
    ticket();
    await screen.findByTestId("ticket-facts");
    expect(screen.queryByTestId("imported-badge")).toBeNull();
  });
});

describe("a work item whose waiting decision would abandon it (#2401)", () => {
  const stopped = {
    ...item,
    state: "needs_human",
    state_display: "Needs a human",
    pending_request: {
      id: "r9",
      work_item_id: "w1",
      kind: "approval",
      payload: { summary: "Approve the move to Abandoned?", gives_up: true },
      requested_at: "2026-11-05T09:40:00Z",
    },
  } as unknown as WorkItemDto;

  it("offers the replay first, and abandoning only last, confirmed", async () => {
    vi.mocked(api.workItem).mockResolvedValue(stopped);
    vi.mocked(api.journey).mockResolvedValue({
      work_item_id: "w1", state: "needs_human", closed: false, graph: { nodes: [], edges: [] }, process: [], moves: [], steps: [],
    } as never);
    vi.mocked(api.workflowNamed).mockResolvedValue(hotfix);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <WorkItemPage params={params} />
        </Suspense>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("button", { name: "Replay the stage" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByTestId("approve-gives-up")).toHaveTextContent("Approve, and give up the work item");
  });
});

