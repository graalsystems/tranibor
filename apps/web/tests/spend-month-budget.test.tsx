import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MonthPanel } from "@/components/spend/month";
import { api } from "@/lib/api";
import { dailyBudgetSet } from "@/lib/spend";
import type { CostReport, PolicyCeilingState } from "@/lib/types";

/**
 * The month's budget against actual (#2400): the daily cap a fresh organisation runs under is the projects'
 * default, which nobody chose. The card says so, and shows neither a month total nor a share computed from
 * it; a budget an administrator set in the organisation's policy ceiling keeps the month's arithmetic.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, costs: vi.fn(), orgCosts: vi.fn(), policyCeiling: vi.fn() } };
});

// 8 projects at the `solo` preset's $150 a day: the €33,120.00 of the issue, over a 30-day month.
const NOW = new Date("2026-11-10T12:00:00Z");
const REPORT: CostReport = {
  group_by: "day",
  currency: "EUR",
  rows: [{ key: "2026-11-03", cost_usd: 1.25, cost_eur: 1.15, runs: 2 }],
  total: { cost_usd: 1.25, cost_eur: 1.15, budget_usd: 1200 },
};
const NO_CEILING: PolicyCeilingState = { ceiling: null, updated_by: null, updated_at: null };
const OTHER_CAPS: PolicyCeilingState = { ceiling: { budgets: { ticket_usd: { M: 20 } } }, updated_by: "ada@acme.test" };
const DAILY_CAP: PolicyCeilingState = {
  ceiling: { budgets: { daily_project_usd: 150 } },
  updated_by: "ada@acme.test",
  updated_at: "2026-11-01T09:00:00Z",
};

async function show(project: string | null = null) {
  document.body.innerHTML = "";
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MonthPanel scope={{ org: "acme", project }} currency="EUR" now={NOW} />
      </QueryClientProvider>,
    );
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.orgCosts).mockResolvedValue(structuredClone(REPORT));
  vi.mocked(api.costs).mockResolvedValue(structuredClone({ ...REPORT, total: { ...REPORT.total, budget_usd: 150 } }));
});

describe("whether a person set the daily budget", () => {
  it("only a daily cap in the organisation's ceiling counts; other caps and no ceiling do not", () => {
    expect(dailyBudgetSet(DAILY_CAP)).toBe(true);
    expect(dailyBudgetSet(OTHER_CAPS)).toBe(false);
    expect(dailyBudgetSet(NO_CEILING)).toBe(false);
    expect(dailyBudgetSet(undefined)).toBe(false);
  });
});

describe("the month's budget against actual (#2400)", () => {
  it("nobody set a budget: says so, names the default daily cap, shows no month total and no share", async () => {
    vi.mocked(api.policyCeiling).mockResolvedValue(OTHER_CAPS);
    await show();
    const month = await screen.findByTestId("month");
    expect(month).toHaveTextContent("No budget set");
    expect(month).toHaveTextContent("The default cap of US$1,200.00 a day applies");
    expect(month).not.toHaveTextContent("33,120");
    expect(month).not.toHaveTextContent("daily budget × days in the month");
    expect(screen.queryByTestId("budget-state")).toBeNull();
    expect(screen.queryByText(/% of the budget spent/)).toBeNull();
    expect(screen.getByTestId("budget-default")).toHaveTextContent("Nobody set a daily budget for the organisation");
    expect(screen.getByTestId("budget-default")).toHaveTextContent("US$1,200.00 a day in all");
  });

  it("a project with no budget set reads its own default cap", async () => {
    vi.mocked(api.policyCeiling).mockResolvedValue(NO_CEILING);
    await show("billing-api");
    expect(await screen.findByTestId("month")).toHaveTextContent("The default cap of US$150.00 a day applies");
    expect(screen.queryByTestId("budget-state")).toBeNull();
    expect(screen.getByTestId("budget-default")).toHaveTextContent("the project's policy (US$150.00 a day)");
  });

  it("a budget an administrator set keeps the month total and the share spent", async () => {
    vi.mocked(api.policyCeiling).mockResolvedValue(DAILY_CAP);
    await show();
    const month = await screen.findByTestId("month");
    expect(month).toHaveTextContent("Budget: daily budget × days in the month");
    expect(month).toHaveTextContent(/33,120\.00/);
    expect(screen.getByTestId("budget-state")).toHaveTextContent("0 % of the budget spent");
    expect(screen.queryByTestId("budget-default")).toBeNull();
    expect(month).not.toHaveTextContent("No budget set");
  });

  it("a budget a person wrote in a project's policy counts, from the report's budget_set", async () => {
    // The organisation's ceiling sets no daily cap, but a person published the project's policy: the API
    // says so (`budget_set`), and the card keeps the month total and the share.
    vi.mocked(api.policyCeiling).mockResolvedValue(NO_CEILING);
    vi.mocked(api.orgCosts).mockResolvedValue(structuredClone({ ...REPORT, total: { ...REPORT.total, budget_set: true } }));
    await show();
    const month = await screen.findByTestId("month");
    expect(month).toHaveTextContent(/33,120\.00/);
    expect(screen.getByTestId("budget-state")).toHaveTextContent("0 % of the budget spent");
    expect(month).not.toHaveTextContent("No budget set");
  });

  it("the report's budget_set false wins over a ceiling read late or not at all", async () => {
    vi.mocked(api.policyCeiling).mockRejectedValue(new Error("403"));
    vi.mocked(api.orgCosts).mockResolvedValue(structuredClone({ ...REPORT, total: { ...REPORT.total, budget_set: false } }));
    await show();
    expect(await screen.findByTestId("month")).toHaveTextContent("No budget set");
    expect(screen.queryByTestId("budget-state")).toBeNull();
  });

  it("when the ceiling cannot be read, claims neither: no month total, no share", async () => {
    vi.mocked(api.policyCeiling).mockRejectedValue(new Error("403"));
    await show();
    const month = await screen.findByTestId("month");
    expect(await screen.findByText("Whether a budget was set could not be read")).toBeInTheDocument();
    expect(month).not.toHaveTextContent("33,120");
    expect(month).not.toHaveTextContent("No budget set");
    expect(screen.queryByTestId("budget-state")).toBeNull();
  });
});
