// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodeSessionsSettingCard, OpenCodeSessionsCard } from "@/components/admin/code-sessions";
import { api, ApiError } from "@/lib/api";
import { codeSessionsApi, resetCodeSessions } from "@/mocks/code-sessions";

/** Administration › Code sessions (S104-08, ADR 0344): the setting, its two numbers, the open sessions and Revoke. */
type Stored = { code_sessions?: string; code_session_budget_usd?: number; code_session_max_hours?: number };
const session = vi.hoisted(() => ({ orgs: [] as Record<string, unknown>[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn(), listOrgCodeSessions: vi.fn(), revokeCodeSession: vi.fn() } };
});

function wrap(node: React.ReactNode) {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>);
}
function setting(stored: Stored, canEdit = true) {
  session.orgs = [{ slug: "acme", name: "Acme", ...stored }];
  wrap(<CodeSessionsSettingCard org="acme" canEdit={canEdit} />);
}
const choice = () => screen.getByLabelText("Members may open code sessions") as HTMLSelectElement;
const budget = () => screen.getByLabelText("Budget of a session (USD)") as HTMLInputElement;
const hours = () => screen.getByLabelText("Longest session (hours, 1 to 12)") as HTMLInputElement;

beforeEach(() => {
  vi.clearAllMocks();
  cleanup();
  resetCodeSessions();
  vi.mocked(api.updateOrg).mockResolvedValue({ slug: "acme", name: "Acme" } as never);
  vi.mocked(api.listOrgCodeSessions).mockImplementation(
    async (org, params = {}) =>
      codeSessionsApi("GET", `/orgs/${org}/code-sessions?${new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])}`, undefined) as never,
  );
  vi.mocked(api.revokeCodeSession).mockImplementation(
    async (org, id, reason) => codeSessionsApi("POST", `/orgs/${org}/code-sessions/${id}/revoke`, { reason }) as never,
  );
});

describe("the code sessions setting", () => {
  it("is off with the defaults while the organisation chose nothing, and says what a local session guarantees and does not", () => {
    setting({});
    expect(choice().value).toBe("off");
    expect(budget().value).toBe("20");
    expect(hours().value).toBe("8");
    expect(screen.getByTestId("code-sessions-guarantee")).toHaveTextContent("It does not guarantee what happens on the person's machine");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("saves the setting, the budget and the hours with PATCH /orgs/{org}", async () => {
    setting({ code_sessions: "off" });
    fireEvent.change(choice(), { target: { value: "on" } });
    fireEvent.change(budget(), { target: { value: "35.5" } });
    fireEvent.change(hours(), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.updateOrg).toHaveBeenCalledWith("acme", { code_sessions: "on", code_session_budget_usd: 35.5, code_session_max_hours: 4 }),
    );
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("sends nothing for hours outside 1 to 12 or a budget that is not positive", async () => {
    setting({ code_sessions: "on" });
    fireEvent.change(hours(), { target: { value: "13" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/whole number of hours from 1 to 12/)).toBeInTheDocument();
    fireEvent.change(hours(), { target: { value: "12" } });
    fireEvent.change(budget(), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(api.updateOrg).not.toHaveBeenCalled();
  });

  it("shows a refusal inline, and is read-only for who does not administer the organisation", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "org_admin only" }));
    setting({ code_sessions: "on" });
    fireEvent.change(hours(), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/org_admin only/)).toBeInTheDocument();
    cleanup();
    setting({ code_sessions: "on" }, false);
    expect(choice().disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});

describe("the open code sessions", () => {
  it("lists them, a subscription session's spend as \"—\", and the revoked one is not there", async () => {
    wrap(<OpenCodeSessionsCard org="acme" />);
    const rows = await screen.findAllByTestId("code-session");
    expect(rows.map((r) => r.getAttribute("data-session"))).toEqual(["cs-3e8a1f20", "cs-91b7c4d5"]);
    expect(within(rows[0]!).getByTestId("code-session-spend")).toHaveTextContent("$1.37");
    expect(within(rows[0]!).getByText("Organisation's key")).toBeInTheDocument();
    expect(within(rows[1]!).getByTestId("code-session-spend")).toHaveTextContent("—");
    expect(within(rows[1]!).getByText("Own subscription")).toBeInTheDocument();
    expect(api.listOrgCodeSessions).toHaveBeenCalledWith("acme", { status: "open" });
  });

  it("revokes with the reason typed, and sends nothing without one", async () => {
    wrap(<OpenCodeSessionsCard org="acme" />);
    const row = (await screen.findAllByTestId("code-session"))[0]!;
    fireEvent.click(within(row).getByRole("button", { name: "Revoke" }));
    const confirm = screen.getByRole("button", { name: "Revoke the session" });
    expect(confirm).toBeDisabled();
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(api.revokeCodeSession).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/^Why it is stopped/), { target: { value: "  wrong branch " } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Revoke the session" }));
    });
    expect(api.revokeCodeSession).toHaveBeenCalledWith("acme", "cs-3e8a1f20", "wrong branch");
    await waitFor(() => expect(screen.getAllByTestId("code-session")).toHaveLength(1));
  });
});
