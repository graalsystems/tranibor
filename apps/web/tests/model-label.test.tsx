import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AccessBody } from "@/components/agents/access-view";
import { AgentComposition } from "@/components/agents/composition";
import { DefinitionView } from "@/components/agents/definition-view";
import { ModelLabel, modelLabelParts } from "@/components/model-label";
import { resolveModel } from "@/lib/model-resolution";
import type { Agent, AgentAccess, AgentSpec, ModelCatalogue } from "@/lib/types";

/**
 * OR-1204-03 (owner review of 2026-12-04): a model is said "<provider logo> <model and version at the
 * provider> (alias <alias>)", resolved down to the provider's model, wherever the agent's page shows one.
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/agents/architect",
  useSearchParams: () => new URLSearchParams(),
}));

const entry = (model_name: string, gateway: NonNullable<ModelCatalogue["entries"][number]["gateway"]>, display_name = model_name) => ({
  id: model_name,
  model_name,
  display_name,
  source: "gateway" as const,
  enabled: true,
  allowed_roles: [],
  usages: ["agent" as const],
  gateway,
});

// What the diametral catalogue will hold once the gateway names the provider's models.
const CATALOGUE: ModelCatalogue = {
  mode: "open",
  gateway: { type: "litellm" },
  tiers: { cheap: null, standard: null, strong: null, aux: null, embed: null, local: null },
  entries: [
    entry("platform/standard", { provider: "anthropic", upstream_model: "anthropic/tranibor-claude-sonnet", provider_model: "anthropic/claude-sonnet-5-5" }),
    entry("platform/cheap", { provider: "anthropic", upstream_model: "anthropic/tranibor-claude-haiku" }),
    entry("platform/decide", { provider: "openai", upstream_model: "openai/tranibor-decide" }, "gpt-6-luna (decision model)"),
  ],
};

describe("the parts of a model's label", () => {
  it("names the provider's model and the profile it is reached by", () => {
    const [row] = resolveModel("profile:standard", CATALOGUE);
    expect(modelLabelParts(row!)).toEqual({
      name: "Claude Sonnet 5.5",
      alias: "standard",
      route: ["profile:standard", "platform/standard", "anthropic/tranibor-claude-sonnet", "anthropic/claude-sonnet-5-5"],
      versioned: true,
    });
    expect(row!.vendor).toBe("anthropic");
  });

  it("falls back to the family an alias names, and says the version is not stated", () => {
    const [row] = resolveModel("profile:cheap", CATALOGUE);
    expect(modelLabelParts(row!)).toMatchObject({ name: "Claude Haiku", alias: "cheap", versioned: false });
    render(<ModelLabel row={row!} />);
    expect(screen.getByTestId("model-label").getAttribute("title")).toMatch(/does not name the provider's model/);
  });

  it("keeps the organisation's own name when the gateway says nothing better, aliased by the gateway name", () => {
    const [row] = resolveModel("platform/decide", CATALOGUE);
    expect(modelLabelParts(row!)).toMatchObject({ name: "gpt-6-luna (decision model)", alias: "platform/decide" });
  });

  it("renders the mark, the name and the alias", () => {
    const [row] = resolveModel("profile:standard", CATALOGUE);
    render(<ModelLabel row={row!} />);
    const label = screen.getByTestId("model-label");
    expect(within(label).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
    expect(label).toHaveTextContent(/^Claude Sonnet 5\.5\s*\(alias standard\)/);
  });
});

const agent = (spec: AgentSpec): Agent =>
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
  }) as Agent;

function seeded(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["model-catalogue", "acme"], CATALOGUE);
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe("the agent's page says the model the same way everywhere", () => {
  it("in the Overview's composition", () => {
    seeded(<AgentComposition org="acme" agent={agent({ model: "profile:standard" } as AgentSpec)} />);
    const row = screen.getByTestId("composition-model-platform/standard");
    expect(within(row).getByTestId("model-label")).toHaveTextContent(/Claude Sonnet 5\.5\s*\(alias standard\)/);
    // The gateway's chain is no longer spelled out beside the name.
    expect(row).not.toHaveTextContent("standard · platform/standard");
  });

  it("in the Definition tab", () => {
    seeded(<DefinitionView org="acme" agent={agent({ model: "profile:standard" } as AgentSpec)} version={null} />);
    const model = screen.getByTestId("definition-model");
    expect(within(model).getByTestId("model-label")).toHaveTextContent(/Claude Sonnet 5\.5/);
    expect(model).toHaveTextContent("profile:standard");
  });

  it("in the Access tab", () => {
    const access: AgentAccess = {
      agent: "architect",
      version: 1,
      project: "dev",
      complete: true,
      inherits: [],
      model: { requested: "profile:standard", resolved: "platform/standard", origin: "agent" },
      tools: [],
      knowledge: [],
      memories: [],
    };
    seeded(<AccessBody access={access} org="acme" />);
    expect(within(screen.getByTestId("access-model")).getByTestId("model-label")).toHaveTextContent(
      /Claude Sonnet 5\.5\s*\(alias standard\)/,
    );
  });
});
