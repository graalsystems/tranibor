import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AgentPage from "@/app/agents/[slug]/page";
import { api } from "@/lib/api";
import type { Agent } from "@/lib/types";

/**
 * The top block of an agent's page (owner review of 2026-12-04, OR-1204-05..07): the gestures at the top
 * right, the description and the tags said once and edited there, and facts that say what they are.
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/agents/architect",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "lea@acme.dev", memberships: [] } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      agent: vi.fn(),
      agents: vi.fn().mockResolvedValue([]),
      agentMetrics: vi.fn().mockResolvedValue({ agent: "architect", days: 30, runs: 0, succeeded: 0, failed: 0, cost_usd: 0 }),
      agentRuns: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      modelCatalogue: vi.fn().mockResolvedValue({ entries: [], tiers: {} }),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      spendReport: vi.fn().mockResolvedValue({ rows: [], totals: {} }),
    },
  };
});

const architect = (over: Partial<Agent> = {}): Agent =>
  ({
    slug: "architect",
    kind: "internal",
    display_name: "Architect",
    description: "Designs the change before anyone writes it.",
    status: "active",
    latest_version: 5,
    stable_version: 4,
    lifecycle: "active",
    scope: "org",
    project: null,
    tags: ["design", "review"],
    can: { publish: true, manage: true, pin: true, fork_scopes: ["personal"] },
    versions: [{ version: 5, spec: {}, checksum: "sha256:abc" }],
    ...over,
  }) as Agent;

async function open() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback="…">
          <AgentPage params={Promise.resolve({ slug: "architect" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
  return screen.findByTestId("agent-top");
}

beforeEach(() => {
  vi.clearAllMocks();
  document.body.innerHTML = "";
});

describe("the agent's top block", () => {
  it("puts Fork, Suspend, Revoke, Stop and Delete in the header's actions, and nowhere else (OR-1204-05)", async () => {
    vi.mocked(api.agent).mockResolvedValue(architect());
    const top = await open();
    const actions = within(top).getByRole("group", { name: "Actions on the agent" });
    expect(actions.closest("header")).not.toBeNull();
    for (const name of ["Fork", "Suspend", "Revoke…", "Stop the agent…", "Delete…"]) {
      expect(within(actions).getByRole("button", { name })).toBeInTheDocument();
      expect(screen.getAllByRole("button", { name })).toHaveLength(1);
    }
  });

  it("says the description and the tags once, in the top block, and edits them there (OR-1204-06)", async () => {
    vi.mocked(api.agent).mockResolvedValue(architect());
    const top = await open();
    expect(screen.getAllByTestId("tags")).toHaveLength(1);
    expect(within(top).getByTestId("tags")).toHaveTextContent("design");
    expect(within(top).getByTestId("agent-description")).toHaveTextContent("Designs the change");
    expect(screen.queryByText("Details")).toBeNull();
    fireEvent.click(within(top).getByRole("button", { name: "Edit details" }));
    const form = within(top).getByRole("form", { name: "Edit details" });
    expect(within(form).getByLabelText("Description")).toHaveValue("Designs the change before anyone writes it.");
  });

  it("names each fact, says where it comes from, and links to where it changes (OR-1204-07)", async () => {
    vi.mocked(api.agent).mockResolvedValue(architect({ candidate_version: 5, candidate_percent: 10 }));
    const top = await open();
    const facts = within(top).getByRole("list", { name: "About this agent" });
    const kind = within(facts).getByTestId("fact-kind");
    expect(kind).toHaveTextContent(/^Kind\s*Internal/);
    expect(kind.getAttribute("title")).toMatch(/does not change/);
    expect(within(kind).queryByRole("link")).toBeNull();
    const scope = within(facts).getByTestId("fact-scope");
    expect(scope).toHaveTextContent(/Scope\s*Organisation/);
    expect(within(scope).getByRole("link")).toHaveAttribute("href", "#agent-scope");
    expect(document.getElementById("agent-scope")).not.toBeNull();
    const status = within(facts).getByTestId("fact-status");
    expect(status).toHaveTextContent(/Status\s*active/i);
    expect(status.getAttribute("title")).toMatch(/top right/);
    const production = within(facts).getByTestId("fact-production");
    expect(production).toHaveTextContent(/Release\s*Production v4/);
    expect(production.getAttribute("title")).toMatch(/version 4 \(the latest is v5\)/);
    expect(within(production).getByRole("link")).toHaveAttribute("href", "/agents/architect?tab=lifecycle");
    expect(within(facts).getByTestId("fact-testing")).toHaveTextContent(/Testing\s*Testing v5 · 10 %/);
    // The overview no longer repeats the channels below the tabs.
    expect(screen.getAllByTestId("channel-production")).toHaveLength(1);
  });

  it("offers no scope link on a common agent, and says to fork it", async () => {
    vi.mocked(api.agent).mockResolvedValue(architect({ scope: "platform", can: { publish: false, manage: false, pin: true, fork_scopes: ["personal"] } }));
    const top = await open();
    const scope = within(top).getByTestId("fact-scope");
    expect(within(scope).queryByRole("link")).toBeNull();
    expect(scope.getAttribute("title")).toMatch(/fork it/);
  });

  it("has a Guardrails tab and a memory search on the Overview (OR-1204-01, OR-1204-08)", async () => {
    vi.mocked(api.agent).mockResolvedValue(architect());
    await open();
    expect(screen.getByRole("link", { name: "Guardrails" })).toHaveAttribute("href", "/agents/architect?tab=guardrails");
    expect(screen.getByTestId("agent-memory-search")).toBeInTheDocument();
  });
});
