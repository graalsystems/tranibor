import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DecisionDAction } from "@/components/actions/decision";
import { propose } from "@/components/actions/status";
import { ConnectAccountRedirect, ReturnAfterConnection } from "@/components/assistants/connected-accounts";
import { api, ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import type { Action } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return { ...reel, api: { ...reel.api, decideAction: vi.fn() } };
});

const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(nav.query) }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, connectAccount: vi.fn(), connectedAccounts: vi.fn() } };
});

const refusedFor = (...connectors: string[]) => {
  const accounts = connectors.map((connector) => ({
    connector,
    connect_url: `https://console.example/me/connected-accounts/${connector}/connect?org=acme&return=%2Fp%2Frh%2Factions%2Fact-1`,
  }));
  return new ApiError(409, {
    title: "State conflict",
    status: 409,
    code: "account_not_connected",
    ...accounts[0],
    accounts,
  } as unknown as ApiError["problem"]);
};
const backTo = (connector: string) => `/p/rh/actions/act-1?connected=${connector}`;

const action = { id: "act-1", origin: "tool", kind: "k", title: "t", status: "pending_approval", approval: { step_up_minutes: 10 } } as Action;

function mount(a: Action = action) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <DecisionDAction projet="rh" action={a} />
    </QueryClientProvider>,
  );
}

describe("deciding on a governed action (ADR 0035, S20-02)", () => {
  it("a rejection says why: the button stays closed without a reason", async () => {
    vi.mocked(api.decideAction).mockResolvedValue(action);
    mount();
    const rejeter = screen.getByRole("button", { name: "Reject" });
    expect(rejeter).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason to reject"), { target: { value: "not hired yet" } });
    expect(rejeter).toBeEnabled();
    fireEvent.click(rejeter);
    await waitFor(() =>
      expect(api.decideAction).toHaveBeenCalledWith("rh", "act-1", { decision: "reject", reason: "not hired yet" }),
    );
  });

  it("approving sends no reason, and a decided action is not decided again", async () => {
    vi.mocked(api.decideAction).mockResolvedValue(action);
    const { unmount } = mount();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.decideAction).toHaveBeenLastCalledWith("rh", "act-1", { decision: "approve" }));
    unmount();
    mount({ ...action, status: "approved" });
    expect(screen.queryByTestId("decision")).toBeNull();
  });

  it("an agent that proposes is named as such", () => {
    expect(propose({ kind: "agent", id: "agent:coordinateur" })).toBe("the agent coordinateur");
    expect(propose({ kind: "user", id: "lea@acme.dev" })).toBe("lea@acme.dev");
  });

  it("a job step that proposes is named as a job, not as an agent (#1364)", () => {
    expect(propose({ kind: "job", id: "job:snapshot", run_id: "r1" })).toBe("the job step snapshot");
  });

  it("says whose account it goes out from, and only when it does (ADR 0385)", () => {
    const { unmount } = mount({ ...action, called_as_approver: ["social-x", "social-linkedin"] });
    expect(screen.getByTestId("called-as-approver")).toHaveTextContent(
      "If you approve, this goes out from your own account on Social X, Social Linkedin.",
    );
    unmount();
    mount();
    expect(screen.queryByTestId("called-as-approver")).toBeNull();
  });

  it("an approval refused for want of an account links to where it is connected (ADR 0385)", async () => {
    vi.mocked(api.decideAction).mockRejectedValue(
      new ApiError(409, {
        title: "State conflict",
        status: 409,
        code: "account_not_connected",
        connect_url: "https://console.example/me/connected-accounts/social-x/connect?org=acme",
      } as ApiError["problem"]),
    );
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/Nothing was decided: your Social X account is not connected/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Connect it, then approve" })).toHaveAttribute(
      "href",
      `/me/connected-accounts/social-x/connect?org=acme&return=${encodeURIComponent(backTo("social-x"))}`,
    );
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("names every account to connect at once, each link coming back to this action (#3919)", async () => {
    vi.mocked(api.decideAction).mockRejectedValue(refusedFor("social-linkedin", "social-x"));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/your Social Linkedin account is not connected/)).toBeVisible();
    expect(screen.getByText(/your Social X account is not connected/)).toBeVisible();
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(
      ["social-linkedin", "social-x"].map(
        (c) => `/me/connected-accounts/${c}/connect?org=acme&return=${encodeURIComponent(backTo(c))}`,
      ),
    );
  });

  it("the link's return brings the person back to the action once the consent is done (#3919)", async () => {
    vi.mocked(assistantsApi.connectAccount).mockResolvedValue({ authorization_url: "https://source.example/authorize" });
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    vi.mocked(api.decideAction).mockRejectedValue(refusedFor("social-x"));
    const { unmount } = mount();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    const href = (await screen.findByRole("link")).getAttribute("href") ?? "";
    unmount();
    const asked = new URL(href, "https://console.example").searchParams;
    render(<ConnectAccountRedirect connector="social-x" org={asked.get("org") ?? ""} returnTo={asked.get("return")} />);
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://source.example/authorize"));
    const onReturn = vi.fn();
    render(<ReturnAfterConnection onReturn={onReturn} />);
    expect(onReturn).toHaveBeenCalledWith(backTo("social-x"));
    vi.unstubAllGlobals();
  });

  it("back on the action, says the account is connected only when it is (#3919)", async () => {
    const called = { ...action, called_as_approver: ["social-x"] };
    const accounts = (status: string) =>
      ({ items: [{ org: "acme", connector: "social-x", status, scopes: [] }] }) as never;
    nav.query = "connected=social-x";
    vi.mocked(assistantsApi.connectedAccounts).mockResolvedValue(accounts("connected"));
    const { unmount } = mount(called);
    expect(await screen.findByText("Your Social X account is connected. You can approve now.")).toBeVisible();
    unmount();

    vi.mocked(assistantsApi.connectedAccounts).mockClear().mockResolvedValue(accounts("reconnect"));
    const second = mount(called);
    await waitFor(() => expect(assistantsApi.connectedAccounts).toHaveBeenCalled());
    expect(screen.queryByTestId("account-connected")).toBeNull();
    second.unmount();

    vi.mocked(assistantsApi.connectedAccounts).mockClear();
    nav.query = "connected=another";
    mount(called);
    expect(assistantsApi.connectedAccounts).not.toHaveBeenCalled();
    expect(screen.queryByTestId("account-connected")).toBeNull();
    nav.query = "";
  });
});
