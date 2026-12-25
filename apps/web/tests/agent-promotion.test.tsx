import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PromotionPanel, PromotionsWaiting } from "@/components/agents/promotion";
import { api } from "@/lib/api";
import type { Agent, AgentPromotionRequest } from "@/lib/types";

/**
 * A personal agent's promotion in the console (S105-18, ADR 0348 §13): its owner asks, sees the request and
 * how it was decided, withdraws it; whoever decides accepts, or refuses with a reason. The agent's `can` says
 * who may; the console never guesses from roles.
 */
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { email: "lea@acme.dev", memberships: [] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      agentPromotionRequests: vi.fn(),
      askAgentPromotion: vi.fn(),
      acceptAgentPromotion: vi.fn(),
      refuseAgentPromotion: vi.fn(),
      withdrawAgentPromotion: vi.fn(),
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "dev" }, { slug: "ops" }], meta: { has_more: false } }),
      allProjects: vi.fn().mockResolvedValue([{ slug: "dev" }, { slug: "ops" }]),
    },
  };
});

const personal = (can: Agent["can"]): Agent => ({
  slug: "summariser",
  kind: "internal",
  display_name: "Summariser",
  status: "active",
  latest_version: 2,
  lifecycle: "active",
  scope: "personal",
  project: null,
  can,
  versions: [],
});

const request = (over: Partial<AgentPromotionRequest> = {}): AgentPromotionRequest => ({
  id: "req-1",
  agent: "summariser",
  agent_name: "Summariser",
  owner: "lea@acme.dev",
  scope: "org",
  project: null,
  version: 2,
  message: "It sums up a thread.",
  status: "pending",
  asked_at: "2026-12-24T10:00:00Z",
  decided_by: null,
  decided_at: null,
  reason: null,
  ...over,
});

const listed = (...items: AgentPromotionRequest[]) =>
  vi.mocked(api.agentPromotionRequests).mockResolvedValue({ items });

async function open(node: ReactNode) {
  document.body.innerHTML = "";
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the agent's promotion panel", () => {
  it("lets the owner ask for a promotion to a project, with a message", async () => {
    listed();
    vi.mocked(api.askAgentPromotion).mockResolvedValue(request());
    await open(<PromotionPanel org="acme" agent={personal({ ask_promotion: true })} />);
    fireEvent.change(screen.getByLabelText("Promote to"), { target: { value: "project" } });
    await waitFor(() => expect(screen.getByLabelText("Project")).toBeTruthy());
    await waitFor(() => expect((screen.getByLabelText("Project") as HTMLSelectElement).value).toBe("dev"));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "  The team needs it.  " } });
    fireEvent.click(screen.getByRole("button", { name: "Ask for promotion" }));
    await waitFor(() =>
      expect(api.askAgentPromotion).toHaveBeenCalledWith("acme", "summariser", {
        scope: "project",
        project: "dev",
        message: "The team needs it.",
      }),
    );
  });

  it("shows the owner their pending request and lets them withdraw it, with no second request", async () => {
    listed(request());
    vi.mocked(api.withdrawAgentPromotion).mockResolvedValue(request({ status: "withdrawn" }));
    // While a request waits, the server no longer offers to ask.
    await open(<PromotionPanel org="acme" agent={personal({ ask_promotion: false })} />);
    expect(await screen.findByText("You asked for version 2 to go to the organisation. It waits for a decision.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ask for promotion" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Withdraw the request" }));
    await waitFor(() => expect(api.withdrawAgentPromotion).toHaveBeenCalledWith("acme", "req-1"));
  });

  it("lets whoever decides accept, or refuse only with a reason", async () => {
    listed(request({ owner: "sam@acme.dev", scope: "project", project: "ops" }));
    vi.mocked(api.refuseAgentPromotion).mockResolvedValue(request({ status: "refused" }));
    await open(<PromotionPanel org="acme" agent={personal({ decide_promotion: true })} />);
    expect(await screen.findByText("sam@acme.dev asks for version 2 to go to the project ops.")).toBeTruthy();
    expect(screen.getByText("It sums up a thread.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Withdraw the request" })).toBeNull();
    const refuse = screen.getByRole("button", { name: "Refuse" }) as HTMLButtonElement;
    expect(refuse.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Reason (to refuse)"), { target: { value: " Duplicates ours. " } });
    expect(refuse.disabled).toBe(false);
    fireEvent.click(refuse);
    await waitFor(() =>
      expect(api.refuseAgentPromotion).toHaveBeenCalledWith("acme", "req-1", { reason: "Duplicates ours." }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(api.acceptAgentPromotion).toHaveBeenCalledWith("acme", "req-1"));
  });

  it("tells the owner why the last request was refused, and lets them ask again", async () => {
    listed(request({ status: "refused", decided_by: "admin@acme.dev", reason: "Name it for what it does." }));
    await open(<PromotionPanel org="acme" agent={personal({ ask_promotion: true })} />);
    expect(
      await screen.findByText(
        "The promotion to the organisation was refused by admin@acme.dev: Name it for what it does.",
      ),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Ask for promotion" })).toBeTruthy();
  });

  it("shows a refusal from the server as it is", async () => {
    listed();
    vi.mocked(api.askAgentPromotion).mockRejectedValue(new Error("the agent has no version to promote"));
    await open(<PromotionPanel org="acme" agent={personal({ ask_promotion: true })} />);
    fireEvent.click(screen.getByRole("button", { name: "Ask for promotion" }));
    expect(await screen.findByText("the agent has no version to promote")).toBeTruthy();
  });

  it("is absent on an agent that is not personal, and when nobody may ask or decide", async () => {
    listed();
    await open(
      <PromotionPanel org="acme" agent={{ ...personal({ ask_promotion: true }), scope: "org" }} />,
    );
    expect(screen.queryByTestId("promotion-panel")).toBeNull();
    expect(api.agentPromotionRequests).not.toHaveBeenCalled();
    await open(<PromotionPanel org="acme" agent={personal({})} />);
    await waitFor(() => expect(api.agentPromotionRequests).toHaveBeenCalled());
    expect(screen.queryByTestId("promotion-panel")).toBeNull();
  });
});

describe("the registry's waiting promotions", () => {
  it("lists the pending requests of others, each a link to its agent, and not the caller's own", async () => {
    listed(
      request({ id: "a", agent: "triage", agent_name: "Triage", owner: "sam@acme.dev" }),
      request({ id: "b", owner: "lea@acme.dev" }),
      request({ id: "c", agent: "old", agent_name: "Old", owner: "max@acme.dev", status: "refused" }),
    );
    await open(<PromotionsWaiting org="acme" />);
    expect(await screen.findByText("A promotion waits for your decision:")).toBeTruthy();
    const link = screen.getByRole("link", { name: "Triage" });
    expect(link.getAttribute("href")).toBe("/agents/triage#agent-promotion");
    expect(screen.queryByRole("link", { name: "Summariser" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Old" })).toBeNull();
  });

  it("counts several, and says nothing when none waits", async () => {
    listed(
      request({ id: "a", agent: "triage", agent_name: "Triage", owner: "sam@acme.dev" }),
      request({ id: "d", agent: "writer", agent_name: "Writer", owner: "max@acme.dev" }),
    );
    await open(<PromotionsWaiting org="acme" />);
    expect(await screen.findByText("2 promotions wait for your decision:")).toBeTruthy();
    listed();
    await open(<PromotionsWaiting org="acme" />);
    await waitFor(() => expect(api.agentPromotionRequests).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId("promotions-waiting")).toBeNull();
  });
});
