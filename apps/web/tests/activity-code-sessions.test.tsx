// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ActivityView } from "@/components/activity/activity-view";
import { entryLabel, statusKind } from "@/lib/activity";
import { api } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { activityApi, resetActivity } from "@/mocks/activity";
import { codeSessionsApi, resetCodeSessions } from "@/mocks/code-sessions";
import { mockCostReport } from "@/mocks/data";

/** Code sessions in Activity (S104-08, ADR 0344): the kind in the filter, their rows, their revocation, their costs. */
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, installations: vi.fn() } };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, activity: vi.fn(), agents: vi.fn(), revokeCodeSession: vi.fn() } };
});

async function show() {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ActivityView org="acme" />
      </QueryClientProvider>,
    );
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  document.body.innerHTML = "";
  resetActivity();
  resetCodeSessions();
  vi.mocked(assistantsApi.installations).mockResolvedValue({ items: [] } as never);
  vi.mocked(api.agents).mockResolvedValue([] as never);
  vi.mocked(api.activity).mockImplementation(async (org, filter = {}) => {
    const query = new URLSearchParams(Object.entries(filter).filter(([, v]) => v) as [string, string][]).toString();
    return activityApi("GET", `/orgs/${org}/activity${query ? `?${query}` : ""}`, undefined) as never;
  });
  vi.mocked(api.revokeCodeSession).mockImplementation(
    async (org, id, reason) => codeSessionsApi("POST", `/orgs/${org}/code-sessions/${id}/revoke`, { reason }) as never,
  );
});

describe("code sessions in Activity", () => {
  it("offers the kind in the filter and narrows the list to it", async () => {
    await show();
    const kind = await screen.findByLabelText("Kind");
    expect([...(kind as HTMLSelectElement).options].map((o) => o.value)).toContain("code_session");
    fireEvent.change(kind, { target: { value: "code_session" } });
    await waitFor(() => expect(api.activity).toHaveBeenLastCalledWith("acme", { kind: "code_session" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "In flight (2)" })).toBeInTheDocument());
    expect(screen.getByRole("heading", { name: "Finished (1)" })).toBeInTheDocument();
    const entries = screen.getAllByTestId("activity-entry");
    expect(entries.map((e) => e.getAttribute("data-entry"))).toEqual(["cs-3e8a1f20", "cs-91b7c4d5", "cs-d204f6aa"]);
  });

  it("names the person, the tool, the credential and the work item, and writes \"—\" for a spend nobody can read", async () => {
    await show();
    const withItem = await screen.findByText("BILL-42", { selector: "a" });
    expect(withItem).toHaveAttribute("href", "/p/billing-api/items/w1");
    const row = (id: string) => document.querySelector(`[data-entry="${id}"]`) as HTMLElement;
    expect(within(row("cs-3e8a1f20")).getByTestId("code-session-of")).toHaveTextContent("claude-code for Léa Martin, Organisation's key");
    expect(within(row("cs-3e8a1f20")).getByTestId("spend-cost")).toHaveTextContent("$1.37");
    const subscription = row("cs-91b7c4d5");
    expect(within(subscription).getByTestId("code-session-of")).toHaveTextContent("Own subscription");
    expect(within(subscription).getByTestId("spend-cost")).toHaveTextContent("—");
    // Its person declared the tokens: shown, and marked as declared, never as a cost.
    expect(within(subscription).getByTestId("spend-tokens")).toHaveTextContent("90 k in");
    expect(within(subscription).getByTestId("tokens-declared")).toHaveTextContent("(declared)");
    expect(within(row("cs-3e8a1f20")).queryByTestId("tokens-declared")).toBeNull();
    expect(within(subscription).getByTestId("elapsed")).toBeInTheDocument();
    // A revoked session ended: it reads as an ended entry with a blocked badge, not revocable again.
    expect(within(row("cs-d204f6aa")).queryByRole("button", { name: "Revoke" })).toBeNull();
    expect(statusKind("revoked")).toBe("blocked");
    expect(entryLabel({ kind: "code_session", id: "cs-91b7c4d5", status: "open", started_at: "", can_stop: true })).toBe("Code session cs-91b7c");
  });

  it("revokes an open session with a reason, and it moves to the finished entries", async () => {
    await show();
    const row = (await screen.findByText("BILL-42", { selector: "a" })).closest("li") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Revoke" }));
    const confirm = screen.getByRole("button", { name: "Revoke the session" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Why it is stopped/), { target: { value: "wrong branch" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Revoke the session" }));
    });
    expect(api.revokeCodeSession).toHaveBeenCalledWith("acme", "cs-3e8a1f20", "wrong branch");
    await waitFor(() => expect(screen.getByRole("heading", { name: "In flight (5)" })).toBeInTheDocument());
  });
});

describe("costs grouped by person and by code session", () => {
  it("adds up the sessions on the organisation's key only, and leaves a subscription's unknown spend out", () => {
    const byPerson = mockCostReport("/orgs/acme/costs?group_by=person");
    expect(byPerson.group_by).toBe("person");
    expect(byPerson.rows.map((r) => r.key)).toEqual(["Léa Martin", "Nina Roy"]);
    const bySession = mockCostReport("/orgs/acme/costs?group_by=code_session");
    expect(bySession.rows.map((r) => r.key)).toEqual(["cs-3e8a1f20", "cs-d204f6aa"]);
    expect(bySession.total.cost_usd).toBeCloseTo(1.79, 5);
    expect(mockCostReport("/projects/checkout-web/costs?group_by=person").rows).toEqual([]);
  });
});
