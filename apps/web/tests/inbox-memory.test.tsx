import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InboxView } from "@/components/inbox-view";
import { api } from "@/lib/api";
import type { MemoryOverview } from "@/lib/types";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgActions: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      budgetAlerts: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      orgEgress: vi.fn().mockResolvedValue({ mode: "enforce", ceiling: {}, rules: [], requests: [], can_decide: false }),
      memoryIngestionFailures: vi.fn(),
    },
  };
});

const failures = (projects: MemoryOverview["projects"]): MemoryOverview => ({ org: "acme", weeks: 4, projects });

function view() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InboxView />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

// On dev the embedding provider ran out of credit: a week of lessons was lost without a word (#2776).
describe("the inbox says when a project's memory stopped learning (#2776)", () => {
  it("lists the project, links its memory page and shows the error", async () => {
    vi.mocked(api.memoryIngestionFailures).mockResolvedValue(
      failures([
        {
          project: "billing-api",
          name: "Billing API",
          enabled: true,
          can_manage: true,
          health: "failing",
          ingestion_failing: true,
          ingestion_failed_at: new Date().toISOString(),
          ingestion_error: "RuntimeError: 504 : embedding provider: no credits",
        },
      ]),
    );
    view();
    const list = await screen.findByTestId("memory-failures");
    expect(within(list).getByRole("link", { name: "Billing API" })).toHaveAttribute("href", "/p/billing-api/memory");
    expect(list.textContent).toContain("no credits");
    expect(list.textContent).toContain("last success never");
  });

  // #3544: every read timed out for a month while the health said "ok".
  it("says when the runs cannot read the memory, with why", async () => {
    vi.mocked(api.memoryIngestionFailures).mockResolvedValue(
      failures([
        {
          project: "learning",
          name: "Learning",
          enabled: true,
          can_manage: true,
          health: "failing",
          health_detail: "reads: no answer within 0.3 s (ReadTimeout)",
          ingestion_failing: false,
          ingestion_error: "",
        },
      ]),
    );
    view();
    const list = await screen.findByTestId("memory-failures");
    expect(list.textContent).toContain("runs get no memory: their last read failed");
    expect(list.textContent).toContain("ReadTimeout");
    expect(list.textContent).not.toContain("last success");
  });

  it("does not tell who cannot change the memory: a reader cannot act on it", async () => {
    vi.mocked(api.memoryIngestionFailures).mockResolvedValue(
      failures([
        { project: "billing-api", name: "Billing API", enabled: true, can_manage: false, health: "failing", ingestion_failing: true },
      ]),
    );
    view();
    await waitFor(() => expect(api.memoryIngestionFailures).toHaveBeenCalledWith("acme"));
    expect(screen.queryByTestId("memory-failures")).toBeNull();
  });

  it("says nothing when no memory fails", async () => {
    vi.mocked(api.memoryIngestionFailures).mockResolvedValue(failures([]));
    view();
    await waitFor(() => expect(api.memoryIngestionFailures).toHaveBeenCalledWith("acme"));
    expect(screen.queryByTestId("memory-failures")).toBeNull();
  });
});
