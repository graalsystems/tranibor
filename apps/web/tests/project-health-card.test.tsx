import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectOverview from "@/app/p/[slug]/page";
import { HEALTH_WEEKS, ProjectHealthCard } from "@/components/project-health-card";
import { api } from "@/lib/api";
import type { ProjectHealth, ProjectHealthWeek } from "@/lib/types";

/** A project's health on its overview (ADR 0347): the API's weeks, read by a person. */
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/p/atlas" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const down = () => Promise.reject(new Error("503 Service Unavailable"));
  return {
    ...real,
    api: {
      ...real.api,
      projectHealth: vi.fn(),
      crossBackend: vi.fn(down),
      project: vi.fn(() => Promise.resolve({ slug: "atlas", status: "active", stats: {} })),
      costs: vi.fn(down),
      dora: vi.fn(down),
      allWorkItems: vi.fn(down),
      workItems: vi.fn(down),
      projectRequirements: vi.fn(down),
      connectors: vi.fn(down),
      workflows: vi.fn(down),
    },
  };
});

const LAST: ProjectHealthWeek = {
  week: "2026-W50",
  start: "2026-12-07",
  end: "2026-12-14",
  complete: true,
  born: { finding: 2, digest: 1, person: 2, automation: 1 },
  born_total: 6,
  ended: { delivered: 2, declined: 1, cancelled: 2 },
  open_at_end: 1,
  spend_usd: 9,
  cost_per_delivered_usd: 4.5,
  human_decisions: { total: 5, by_kind: { approval: 4, task: 1 }, per_delivered: 2.5, people: 2, top_person_share: 0.6 },
  platform_decisions: 1,
  lead_time: { median_hours: 36, p90_hours: 48, sample: 2 },
};
const CURRENT: ProjectHealthWeek = {
  week: "2026-W51",
  start: "2026-12-14",
  end: "2026-12-21",
  complete: false,
  born_total: 0,
  open_at_end: 1,
};

const HEALTH: ProjectHealth = {
  project: "acme/atlas",
  read_at: "2026-12-16T12:00:00Z",
  weeks: [LAST, CURRENT],
  overall: { ...LAST, week: "all", complete: false },
  withheld: 1,
  drift_threshold: 0.25,
  drift: [
    { metric: "not_delivered_share", week: "2026-W50", current: 0.6, baseline: 0.2, change: 2, drifting: true },
    { metric: "cost_per_delivered_usd", week: "2026-W50", current: 4.5, baseline: 4.4, change: 0.02, drifting: false },
  ],
};

async function show(node: ReactNode) {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback="…">{node}</Suspense>
      </QueryClientProvider>,
    );
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  document.body.innerHTML = "";
});

describe("the project's health card", () => {
  it("shows the window's totals, what drifts, and one row per week, newest first", async () => {
    vi.mocked(api.projectHealth).mockResolvedValue(HEALTH);
    await show(<ProjectHealthCard slug="atlas" />);
    const card = await screen.findByTestId("project-health");
    expect(api.projectHealth).toHaveBeenCalledWith("atlas", HEALTH_WEEKS);
    expect(screen.getByText("The last 8 weeks")).toBeInTheDocument();

    const drifting = within(card).getByRole("list", { name: "Measures that drift" });
    expect(within(drifting).getAllByRole("listitem")).toHaveLength(1);
    expect(within(drifting).getByText("Not delivered share up 200 % in 2026-W50")).toBeInTheDocument();

    expect(within(card).getByText("50 %")).toBeInTheDocument(); // 3 of 6 born from findings
    expect(within(card).getByText("Work items born: 6")).toBeInTheDocument();
    expect(within(card).getByText("60 % declined or cancelled")).toBeInTheDocument();
    expect(within(card).getByText("People who decided: 2, the busiest took 60 %")).toBeInTheDocument();
    expect(within(card).getByText("Decisions the platform took by a rule")).toBeInTheDocument();
    expect(within(card).getByText("Work items you may not read, counted in nothing above: 1")).toBeInTheDocument();

    // The weeks scroll sideways on a narrow screen: a keyboard reaches them (axe: scrollable-region-focusable).
    expect(card.querySelector("table")?.parentElement?.tabIndex).toBe(0);
    const rows = card.querySelectorAll("tbody tr");
    expect([...rows].map((row) => row.getAttribute("data-week"))).toEqual(["2026-W51", "2026-W50"]);
    const last = within(rows[1] as HTMLElement);
    expect(last.getByText("6 (3)")).toBeInTheDocument();
    expect(last.getByText("5 (2)")).toBeInTheDocument();
    expect(last.getByText("36 h")).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByText("in progress")).toBeInTheDocument();
  });

  it("says so when no work item lived in the window", async () => {
    const empty: ProjectHealthWeek = { week: "all", start: "2026-10-26", end: "2026-12-21", complete: false };
    vi.mocked(api.projectHealth).mockResolvedValue({ ...HEALTH, weeks: [], overall: empty, drift: [], withheld: 0 });
    await show(<ProjectHealthCard slug="atlas" />);
    expect(await screen.findByText("No work item was born, ended or open in these weeks.")).toBeInTheDocument();
    expect(screen.queryByTestId("project-health")).toBeNull();
  });

  it("is on the project's overview", async () => {
    vi.mocked(api.projectHealth).mockResolvedValue(HEALTH);
    await show(<ProjectOverview params={Promise.resolve({ slug: "atlas" })} />);
    expect(await screen.findByTestId("project-health")).toBeInTheDocument();
    expect(api.projectHealth).toHaveBeenCalledWith("atlas", HEALTH_WEEKS);
  });
});
