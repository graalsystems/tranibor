import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AgentComposition } from "@/components/agents/composition";
import { DefinitionView } from "@/components/agents/definition-view";
import { AgentGuardrailsTab } from "@/components/agents/guardrails-view";
import { AgentMemorySearch, memoryChoice } from "@/components/agents/memory-search";
import { api } from "@/lib/api";
import type { Agent, AgentAccess, AgentSpec, ModelCatalogue } from "@/lib/types";
import { pick } from "./pick";

/**
 * The agent page's sections of the owner review of 2026-12-04: the guardrails (OR-1204-01), the reasoning
 * effort (OR-1204-02) and a search of the agent's memory (OR-1204-08).
 */
const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => "/agents/architect",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "lea@acme.dev", memberships: [] } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "dev", name: "Dev" }, { slug: "ops" }], meta: { has_more: false } }),
      allProjects: vi.fn().mockResolvedValue([{ slug: "dev", name: "Dev" }, { slug: "ops" }]),
      agentAccess: vi.fn(),
      memories: vi.fn().mockResolvedValue([{ slug: "handbook", scope: "global", display_name: "Handbook" }]),
      memorySearch: vi.fn(),
      searchGlobalMemory: vi.fn(),
      modelCatalogue: vi.fn(),
      tryPermissionCall: vi.fn(),
    },
  };
});

const agentWith = (spec: AgentSpec, over: Partial<Agent> = {}): Agent =>
  ({
    slug: "architect",
    kind: "internal",
    display_name: "Architect",
    status: "active",
    lifecycle: "active",
    latest_version: 1,
    scope: "org",
    can: { publish: true, manage: true, pin: true, fork_scopes: [] },
    versions: [{ version: 1, spec, checksum: "sha256:1", pinned_by: [] }],
    ...over,
  }) as Agent;

function wrap(node: ReactNode, seed?: (client: QueryClient) => void) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  seed?.(client);
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

beforeEach(() => vi.clearAllMocks());

const ACCESS: AgentAccess = {
  agent: "architect",
  version: 1,
  project: "dev",
  complete: true,
  inherits: [],
  model: { requested: "profile:standard", resolved: "platform/standard", origin: "agent" },
  tools: [],
  knowledge: [],
  memories: [],
  guardrails: {
    rules: [{ effect: "deny", rule: "egress(*.evil.example)", level: "ceiling", source: "rule", locked: true }],
    defaults: [],
    content: [
      { name: "injection", value: "block", level: "project" },
      { name: "pii", value: "mask (email)", level: "ceiling", locked: true },
    ],
    limits: [{ name: "tool calls per run", value: "200", level: "project" }],
  },
};

describe("the Guardrails tab (OR-1204-01)", () => {
  it("says the guardrails of the chosen project, in words, with where each level changes", async () => {
    vi.mocked(api.agentAccess).mockResolvedValue(ACCESS);
    await act(async () => void wrap(<AgentGuardrailsTab org="acme" agent={agentWith({})} project={null} />));
    const card = await screen.findByTestId("access-guardrails");
    expect(api.agentAccess).toHaveBeenCalledWith("acme", "architect", "dev", undefined);
    expect(within(card).getByText("Runs in this organisation may not reach any host under evil.example.")).toBeTruthy();
    const content = within(screen.getByTestId("guardrails-content"));
    expect(content.getByText("Prompt injection")).toBeTruthy();
    expect(content.getByText("Personal data")).toBeTruthy();
    expect(within(screen.getByTestId("guardrails-limits")).getByText("Tool calls per run")).toBeTruthy();
    const href = (testid: string, name: string) =>
      within(screen.getByTestId(testid)).getByRole("link", { name }).getAttribute("href");
    expect(href("where-ceiling", "Open the policy ceiling")).toBe("/admin#policy-ceiling");
    expect(href("where-project", "Open the project's guardrails")).toBe("/p/dev/settings/security#guardrails");
    expect(href("where-project", "Open its network")).toBe("/p/dev/settings/security#network");
    expect(href("where-agent", "Open its definition")).toBe("/agents/architect?tab=definition&edit=1");
    expect(href("where-agent", "What it reaches in this project")).toBe("/agents/architect?tab=access&project=dev");
    expect(href("where-network", "Open the egress allowlist")).toBe("/admin/egress");
  });

  it("changes project in the address", async () => {
    vi.mocked(api.agentAccess).mockResolvedValue(ACCESS);
    await act(async () => void wrap(<AgentGuardrailsTab org="acme" agent={agentWith({})} project="dev" />));
    await screen.findByTestId("access-guardrails");
    await pick(screen.getByLabelText("Project"), "ops");
    expect(replace).toHaveBeenCalledWith("/agents/architect?tab=guardrails&project=ops");
  });
});

const CATALOGUE: ModelCatalogue = {
  mode: "open",
  gateway: { type: "litellm" },
  tiers: { cheap: null, standard: null, strong: null, aux: null, embed: null, local: null },
  entries: [
    {
      id: "s",
      model_name: "platform/standard",
      display_name: "platform/standard",
      source: "gateway",
      enabled: true,
      allowed_roles: [],
      usages: ["agent"],
      gateway: { provider: "openai", upstream_model: "openai/gpt-4o-mini", supports_reasoning: false },
    },
  ],
};

describe("the reasoning effort (OR-1204-02)", () => {
  const composition = (spec: AgentSpec, over: Partial<Agent> = {}) =>
    wrap(<AgentComposition org="acme" agent={agentWith(spec, over)} />, (client) =>
      client.setQueryData(["model-catalogue", "acme"], CATALOGUE),
    );

  it("shows the version's effort on the Overview, where it is set, and a way to change it", () => {
    composition({ model: "profile:standard", effort: "high" } as AgentSpec);
    const line = screen.getByTestId("composition-effort");
    expect(within(line).getByTestId("composition-effort-gauge")).toHaveAttribute("data-effort", "high");
    expect(line).toHaveTextContent("set in this version");
    expect(within(line).getByRole("link", { name: "Change it" })).toHaveAttribute(
      "href",
      "/agents/architect?tab=definition&edit=1",
    );
    // The catalogue says the model does not reason: the effort is said not to apply.
    expect(screen.getByTestId("composition-effort-ignored")).toBeTruthy();
  });

  it("says Auto when the version sets none, and only points at the definition for a reader", () => {
    composition({ model: "profile:standard" } as AgentSpec, { can: { publish: false, manage: false, pin: false, fork_scopes: [] } });
    const line = screen.getByTestId("composition-effort");
    expect(within(line).getByTestId("composition-effort-gauge")).toHaveAttribute("data-effort", "auto");
    expect(line).toHaveTextContent("the provider decides");
    expect(within(line).getByRole("link", { name: "See the definition" })).toHaveAttribute("href", "/agents/architect?tab=definition");
    expect(screen.queryByTestId("composition-effort-ignored")).toBeNull();
  });

  it("shows it in the Definition tab's model and runtime group", () => {
    wrap(<DefinitionView org="acme" agent={agentWith({ effort: "max" } as AgentSpec)} version={null} />);
    expect(screen.getByTestId("definition-effort")).toHaveAttribute("data-effort", "max");
  });
});

describe("searching the agent's memory (OR-1204-08)", () => {
  const SPEC = {
    memories: [
      { scope: "project", slug: "own", mode: "write" },
      { scope: "global", slug: "handbook", mode: "read" },
    ],
  } as AgentSpec;

  it("maps a binding to the memory API's choice", () => {
    expect(memoryChoice({ scope: "project", slug: "shared", mode: "write" }, "architect")).toEqual({});
    expect(memoryChoice({ scope: "project", slug: "own", mode: "write" }, "architect")).toEqual({ memory: "own", agent: "architect" });
    expect(memoryChoice({ scope: "project", slug: "adrs", mode: "read" }, "architect")).toEqual({ memory: "adrs" });
  });

  it("searches its own memory in a project, then an organisation memory", async () => {
    vi.mocked(api.memorySearch).mockResolvedValue([
      { id: "m1", kind: "decision", subject: "db", content: "We keep PostgreSQL.", valid_from: "2026-11-01T00:00:00Z" },
    ] as never);
    vi.mocked(api.searchGlobalMemory).mockResolvedValue([]);
    await act(async () => void wrap(<AgentMemorySearch org="acme" agent={agentWith(SPEC)} />));
    const box = screen.getByTestId("agent-memory-search");
    await waitFor(() => expect(within(box).getByLabelText("Project")).toHaveValue("Dev"));
    fireEvent.change(within(box).getByRole("searchbox"), { target: { value: "database" } });
    fireEvent.click(within(box).getByRole("button", { name: "Search" }));
    expect(await within(box).findByText("We keep PostgreSQL.")).toBeTruthy();
    expect(api.memorySearch).toHaveBeenCalledWith("dev", "database", { memory: "own", agent: "architect" });
    expect(within(box).getByTestId("agent-memory-open")).toHaveAttribute("href", "/p/dev/memory");

    fireEvent.change(within(box).getByLabelText("Memory"), { target: { value: "global:handbook" } });
    expect(within(box).queryByLabelText("Project")).toBeNull();
    fireEvent.click(within(box).getByRole("button", { name: "Search" }));
    await waitFor(() => expect(api.searchGlobalMemory).toHaveBeenCalledWith("acme", "handbook", "database"));
    expect(within(box).getByTestId("agent-memory-open")).toHaveAttribute("href", "/memories/handbook");
  });

  it("says when the version binds no memory", () => {
    wrap(<AgentMemorySearch org="acme" agent={agentWith({ memories: [] } as AgentSpec)} />);
    expect(screen.getByTestId("agent-memory-none")).toHaveTextContent("This version binds no memory.");
  });

  it("is linked from the composition's memory section", () => {
    wrap(<AgentComposition org="acme" agent={agentWith(SPEC)} />);
    expect(screen.getByTestId("composition-memory-search")).toHaveAttribute("href", "#agent-memory");
  });
});
