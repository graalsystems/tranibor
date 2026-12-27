import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InboxView } from "@/components/inbox-view";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
const acknowledgeBudgetAlert = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "billing-api" }], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgActions: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      orgEgress: vi.fn().mockResolvedValue({ mode: "enforce", ceiling: {}, rules: [], requests: [], can_decide: false }),
      budgetAlerts: vi.fn().mockResolvedValue({ meta: { has_more: false, next_cursor: null }, items: [
        {
          id: "b1",
          scope: "project",
          subject: "billing-api",
          period: "day",
          period_key: "2026-10-16",
          threshold: 80,
          spent_usd: 8.5,
          budget_usd: 10,
          status: "open",
          can_acknowledge: true,
        },
        {
          id: "b2",
          scope: "agent",
          subject: "coordinator",
          period: "day",
          period_key: "2026-10-16",
          threshold: 100,
          spent_usd: 4.2,
          budget_usd: 4,
          status: "open",
          can_acknowledge: false,
        },
        {
          id: "b3",
          scope: "installation",
          subject: "ask",
          period: "month",
          period_key: "2026-10",
          threshold: 80,
          spent_usd: 410,
          budget_usd: 500,
          status: "open",
          can_acknowledge: true,
        },
      ] }),
      acknowledgeBudgetAlert,
    },
  };
});

function view() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InboxView heading="h2" />
    </QueryClientProvider>,
  );
}

describe("acknowledging a budget alert (decision of 2026-10-16)", () => {
  it("names an assistant's month, not a day, and leads to the assistant", async () => {
    view();
    fireEvent.click(await screen.findByTestId("entry-budget:b3"));
    const item = screen.getByTestId("budget-b3");
    expect(item).toHaveTextContent("Assistant ask has spent 80 % of its monthly budget: $410.00 of $500.00 this month.");
    expect(within(item).getByRole("link", { name: "The assistant" })).toHaveAttribute("href", "/assistants/manage/ask");
  });

  it("offers the gesture only on the alerts the person may acknowledge, and says who can on the others", async () => {
    view();
    // The first alert is shown: its owner may acknowledge it.
    expect(within(await screen.findByTestId("budget-b1")).getAllByRole("button", { name: "Acknowledge" })).toHaveLength(1);
    fireEvent.click(screen.getByTestId("entry-budget:b2"));
    expect(screen.getByTestId("budget-owner-b2")).toHaveTextContent("An organisation owner or administrator acknowledges it.");
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });

  it("shows the API's refusal, should the role change after the read, instead of swallowing it", async () => {
    acknowledgeBudgetAlert.mockRejectedValue(new Error("acknowledging a budget alert needs the project owner role or above"));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByText(/needs the project owner role or above/)).toBeInTheDocument();
    expect(acknowledgeBudgetAlert).toHaveBeenCalledWith("acme", "b1");
  });
});
