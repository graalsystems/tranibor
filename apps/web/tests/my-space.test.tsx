// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SpaceAutomationsPage from "@/app/space/automations/page";
import SpaceLayout from "@/app/space/layout";
import SpaceOverviewPage from "@/app/space/page";
import { SpaceSpend } from "@/components/space/spend";
import { api, ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import type { CostReport, MySpace, SpaceAutomation } from "@/lib/types";

/**
 * My space (S105-10, S105-13, ADR 0348): the single list of what runs in the person's name with its gestures, what
 * becomes of the space if they leave, said while they can act on it, the overview's waiting band that answers the proposal the waiting list links to, and the spend
 * that says which project a discussion was about.
 */
const search = vi.hoisted(() => ({ value: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/space",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => search.value,
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", name: "Acme" }], me: null }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      mySpace: vi.fn(),
      mySpaceAutomations: vi.fn(),
      pauseMySpaceAutomation: vi.fn(),
      resumeMySpaceAutomation: vi.fn(),
      deleteMySpaceAutomation: vi.fn(),
      mySpaceRuns: vi.fn(),
      mySpaceCosts: vi.fn(),
      myEventProposal: vi.fn(),
      confirmMyEventProposal: vi.fn(),
      refuseMyEventProposal: vi.fn(),
    },
  };
});
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, waiting: vi.fn() } };
});

const space = (changes: Partial<MySpace> = {}): MySpace => ({
  id: "s1",
  org: "acme",
  created_at: "2026-12-01T10:00:00Z",
  state: "active",
  month: { period: "2026-12", spent_usd: 18.4, cap_usd: 50 },
  counts: { discussions: 91, automations_active: 3, runs_open: 1, waiting: 2 },
  policy: {
    may_spend: true,
    month_cap_usd: 50,
    run_cap_usd: null,
    network: { allow_domains: [], deny_domains: [] },
    memory_enabled: true,
    personal_runner_allowed: true,
    lent_subscription_allowed: true,
    search_may_reuse_queries: false,
    run_retention_days: 90,
    discussion_retention_days: null,
  },
  ...changes,
});

const automation = (changes: Partial<SpaceAutomation>): SpaceAutomation => ({
  id: "recipe:a1",
  kind: "recipe",
  title: "Expense lines",
  trigger: "Every Monday at 08:00",
  last_run: { at: "2026-12-21T08:00:00Z", outcome: "succeeded", work_item_id: "w1" },
  next_run_at: "2026-12-28T08:00:00Z",
  month_spent_usd: 4.1,
  state: "active",
  state_detail: null,
  open_path: "/artifacts/a1",
  ...changes,
});

const ROWS = [
  automation({}),
  automation({
    id: "task:t1",
    kind: "task",
    title: "Collections digest",
    state: "failing",
    state_detail: "The last two runs failed: the connector refused the call.",
    last_run: { at: "2026-12-21T07:00:00Z", outcome: "failed", work_item_id: "w2" },
  }),
  automation({ id: "event_rule:e1", kind: "event_rule", title: "When a Teams message names me", state: "paused", last_run: null, next_run_at: null }),
  automation({ id: "task:t2", kind: "task", title: "Weekly review", state: "stopped", state_detail: "Its assistant was removed." }),
];

function show(page: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

beforeEach(() => {
  vi.resetAllMocks();
  search.value = new URLSearchParams();
  vi.mocked(api.mySpace).mockResolvedValue(space());
  vi.mocked(api.mySpaceAutomations).mockResolvedValue({ items: ROWS, meta: { has_more: false } });
  vi.mocked(api.mySpaceRuns).mockResolvedValue({ items: [], meta: { has_more: false } });
  vi.mocked(assistantsApi.waiting).mockResolvedValue({ count: 0, items: [] });
});
afterEach(() => vi.unstubAllGlobals());

describe("what runs in my name", () => {
  it("lists every kind as one row, with its sentence, its last run and a failing one's reason", async () => {
    show(<SpaceAutomationsPage />);
    const failing = await screen.findByTestId("space-automation-task:t1");
    expect(within(failing).getByTestId("automation-state").textContent).toBe("Failing");
    expect(within(failing).getByTestId("automation-detail").textContent).toContain("the connector refused the call");
    const first = screen.getByTestId("space-automation-recipe:a1");
    expect(first.textContent).toContain("Every Monday at 08:00");
    expect(within(first).getByTestId("automation-last-run").textContent).toContain("succeeded");
    expect(within(first).getByRole("link", { name: "Expense lines" }).getAttribute("href")).toBe("/artifacts/a1");
  });

  it("pauses an active row, resumes a paused one and deletes after a confirmation, each on its own endpoint", async () => {
    vi.mocked(api.pauseMySpaceAutomation).mockResolvedValue(automation({ state: "paused" }));
    vi.mocked(api.resumeMySpaceAutomation).mockResolvedValue(automation({ id: "event_rule:e1" }));
    vi.mocked(api.deleteMySpaceAutomation).mockResolvedValue(undefined);
    show(<SpaceAutomationsPage />);
    const active = await screen.findByTestId("space-automation-recipe:a1");
    fireEvent.click(within(active).getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(api.pauseMySpaceAutomation).toHaveBeenCalledWith("acme", "recipe:a1"));

    const paused = screen.getByTestId("space-automation-event_rule:e1");
    expect(within(paused).queryByRole("button", { name: "Pause" })).toBeNull();
    fireEvent.click(within(paused).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(api.resumeMySpaceAutomation).toHaveBeenCalledWith("acme", "event_rule:e1"));

    const failing = screen.getByTestId("space-automation-task:t1");
    fireEvent.click(within(failing).getByRole("button", { name: "Delete" }));
    expect(api.deleteMySpaceAutomation).not.toHaveBeenCalled();
    fireEvent.click(within(within(failing).getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteMySpaceAutomation).toHaveBeenCalledWith("acme", "task:t1"));
    expect(api.pauseMySpaceAutomation).toHaveBeenCalledTimes(1);
    expect(api.resumeMySpaceAutomation).toHaveBeenCalledTimes(1);
  });

  it("offers a stopped row only its deletion", async () => {
    show(<SpaceAutomationsPage />);
    const stopped = await screen.findByTestId("space-automation-task:t2");
    expect(within(stopped).queryByRole("button", { name: "Pause" })).toBeNull();
    expect(within(stopped).queryByRole("button", { name: "Resume" })).toBeNull();
    expect(within(stopped).getByRole("button", { name: "Delete" })).toBeTruthy();
  });

  it("says why an administrator's suspension refuses a gesture, in the API's own words (ADR 0356 §4)", async () => {
    const detail = "an administrator suspended this automation: too many calls. Only an administrator can resume it; you can still run it by hand";
    const refused = () => new ApiError(409, { title: "Conflict", detail, code: "automation_suspended" });
    vi.mocked(api.pauseMySpaceAutomation).mockRejectedValue(refused());
    vi.mocked(api.resumeMySpaceAutomation).mockRejectedValue(refused());
    vi.mocked(api.deleteMySpaceAutomation).mockRejectedValue(refused());
    show(<SpaceAutomationsPage />);
    // Suspended since the list was read: the row still offers the gesture, and the refusal says why.
    const active = await screen.findByTestId("space-automation-recipe:a1");
    fireEvent.click(within(active).getByRole("button", { name: "Pause" }));
    expect((await within(active).findByRole("alert")).textContent).toContain(detail);
    const paused = screen.getByTestId("space-automation-event_rule:e1");
    fireEvent.click(within(paused).getByRole("button", { name: "Resume" }));
    expect((await within(paused).findByRole("alert")).textContent).toContain(detail);
    const failing = screen.getByTestId("space-automation-task:t1");
    fireEvent.click(within(failing).getByRole("button", { name: "Delete" }));
    fireEvent.click(within(within(failing).getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    expect((await within(failing).findByRole("alert")).textContent).toContain(detail);
  });

  it("names the endpoints of the contract", async () => {
    const real = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const fetched = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify({ items: [], meta: { has_more: false } }), { status: 200 }));
    vi.stubGlobal("fetch", fetched);
    await real.api.pauseMySpaceAutomation("acme", "task:t1");
    await real.api.resumeMySpaceAutomation("acme", "task:t1");
    await real.api.mySpaceRuns("acme", { open: false, limit: 5 });
    await real.api.mySpaceCosts("acme", "automation", { since: "2026-12-01" });
    fetched.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await real.api.deleteMySpaceAutomation("acme", "task:t1");
    const calls = fetched.mock.calls.map(([url, init]) => `${init?.method ?? "GET"} ${url}`);
    expect(calls).toEqual([
      "POST /api/v1/orgs/acme/me/space/automations/task%3At1/pause",
      "POST /api/v1/orgs/acme/me/space/automations/task%3At1/resume",
      "GET /api/v1/orgs/acme/me/space/runs?open=false&limit=5",
      "GET /api/v1/orgs/acme/me/space/costs?group_by=automation&since=2026-12-01",
      "DELETE /api/v1/orgs/acme/me/space/automations/task%3At1",
    ]);
  });
});

describe("leaving the organisation", () => {
  it("is said on the overview while the person can still act on it, and the header holds the month against the cap", async () => {
    show(
      <SpaceLayout>
        <SpaceOverviewPage />
      </SpaceLayout>,
    );
    expect((await screen.findByTestId("space-month")).textContent).toMatch(/18\.40 \/ \S*50\.00/);
    const notice = screen.getByTestId("space-leaving").textContent ?? "";
    expect(notice).toContain("you can no longer open it");
    expect(notice).toContain("Download what you want to keep");
  });

  it("leaves every gesture on what runs in their name: a member's space is never read-only to them", async () => {
    show(<SpaceAutomationsPage />);
    await screen.findByTestId("space-automation-recipe:a1");
    expect(screen.queryByTestId("space-frozen")).toBeNull();
    expect(screen.getAllByRole("button", { name: /Pause|Resume/ }).length).toBeGreaterThan(0);
  });
});

describe("the overview", () => {
  it("answers the proposal the waiting list links to, and counts what is in the space", async () => {
    search.value = new URLSearchParams("proposal=p9");
    vi.mocked(assistantsApi.waiting).mockResolvedValue({
      count: 1,
      items: [
        {
          kind: "proposal",
          source: "event_proposal",
          id: "p9",
          what: "Weekly collections",
          where: { org: "acme", project_slug: "billing-api" },
          since: "2026-12-21T07:00:00Z",
          open_path: "/space?proposal=p9",
        },
      ],
    } as never);
    vi.mocked(api.myEventProposal).mockResolvedValue({
      id: "p9",
      org: "acme",
      project_slug: "billing-api",
      workflow: "collect",
      title: "Weekly collections",
      fields: {},
      status: "proposed",
      expires_at: "2026-12-28T07:00:00Z",
    } as never);
    vi.mocked(api.confirmMyEventProposal).mockResolvedValue({} as never);
    show(<SpaceOverviewPage />);
    const asked = await screen.findByTestId("space-waiting-asked");
    expect(within(asked).getByTestId("event-proposal-p9")).toBeTruthy();
    // The proposal is drawn once, first, not again in the list below it.
    expect(screen.getAllByTestId("event-proposal-p9")).toHaveLength(1);
    fireEvent.click(within(asked).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(api.confirmMyEventProposal).toHaveBeenCalledWith("p9"));
    const counts = await screen.findByTestId("space-counts");
    expect(counts.textContent).toContain("91");
    expect(counts.textContent).toContain("$18.40");
  });
});

describe("a search engine that may reuse what the person searches for", () => {
  const SENTENCE =
    "Web searches made from your space, in a discussion with an assistant too, may go to a search engine that may reuse what you search for. Your organisation's administrator decided it.";

  it("is said on the overview when the organisation accepted it", async () => {
    const told = space();
    vi.mocked(api.mySpace).mockResolvedValue({ ...told, policy: { ...told.policy, search_may_reuse_queries: true } });
    show(<SpaceOverviewPage />);
    expect((await screen.findByTestId("space-search-reuse")).textContent).toBe(SENTENCE);
  });

  it("is not said otherwise", async () => {
    show(<SpaceOverviewPage />);
    await screen.findByTestId("space-counts");
    expect(screen.queryByTestId("space-search-reuse")).toBeNull();
    expect(screen.queryByText(/may reuse what you search for/)).toBeNull();
  });
});

describe("the spend", () => {
  it("says which project a row's discussions were about, and the month's cap", async () => {
    const report: CostReport = {
      group_by: "automation",
      rows: [
        { key: "recipe:a1", cost_usd: 4.1, cost_eur: 3.8 },
        { key: "—", cost_usd: 2.5, cost_eur: 2.3, subject_project: "billing-api" },
      ],
      total: { cost_usd: 6.6, budget_usd: 50 },
    };
    vi.mocked(api.mySpaceCosts).mockResolvedValue(report);
    show(<SpaceSpend org="acme" />);
    await screen.findByTestId("space-spend-total");
    fireEvent.change(screen.getByRole("combobox", { name: "By" }), { target: { value: "automation" } });
    await waitFor(() => expect(api.mySpaceCosts).toHaveBeenCalledWith("acme", "automation", expect.anything()));
    const rows = await screen.findByTestId("space-spend-rows");
    await waitFor(() => expect(rows.textContent).toContain("Expense lines"));
    expect(within(rows).getByTestId("spend-subject").textContent).toBe("about billing-api");
    expect(rows.textContent).toContain("Discussions and launches");
    expect(screen.getByTestId("space-spend-total").textContent).toContain("$50.00");
  });
});
