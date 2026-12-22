import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentComposition } from "@/components/agents/composition";
import { GuardrailsCard } from "@/components/agents/guardrails-view";
import { AgentOwnGuardrails, ownGuardrails } from "@/components/agents/own-guardrails";
import type { Agent, AgentAccess, AgentSpec } from "@/lib/types";

/**
 * Owner review of 2026-12-05: an agent carries guardrails of its own, in every project, summed up in the
 * Composition card; the organisation and a project add theirs, shown apart on the Guardrails tab.
 */
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/agents/architect" }));

const GUARDED = {
  instructions: "Decide.",
  permissions: { deny: ["mcp:github/delete_*"], ask: ["egress(api.example.com)"], default: "ask" },
  content: { injection: "block", pii: { mode: "mask", types: ["email"] }, moderation: { mode: "off" } },
  network: { domains: ["docs.example.com"] },
} as AgentSpec;

const agentOf = (spec: AgentSpec): Agent => ({
  slug: "architect",
  kind: "internal",
  display_name: "Architect",
  status: "active",
  lifecycle: "active",
  latest_version: 1,
  scope: "org",
  versions: [{ version: 1, spec, checksum: "sha256:1", pinned_by: [] }],
});

const composition = (spec: AgentSpec) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AgentComposition org="acme" agent={agentOf(spec)} />
    </QueryClientProvider>,
  );

describe("the agent's own guardrails", () => {
  it("reads rules, default, the content checks that are on, and the network from the spec alone", () => {
    const own = ownGuardrails(GUARDED);
    expect(own.rules.map((r) => [r.effect, r.rule, r.level])).toEqual([
      ["deny", "mcp:github/delete_*", "agent"],
      ["ask", "egress(api.example.com)", "agent"],
    ]);
    expect(own.fallback).toBe("ask");
    expect(own.content).toEqual([
      { name: "injection", value: "block" },
      { name: "pii", value: "mask (email)" },
    ]);
    expect(own.hosts).toEqual(["docs.example.com"]);
    expect(ownGuardrails({ instructions: "x", network: { domains: null } } as AgentSpec).hosts).toBeNull();
  });

  it("sums them up in the Composition card, with a link to the Guardrails tab", () => {
    composition(GUARDED);
    const section = within(screen.getByTestId("composition-guardrails"));
    expect(section.getByTestId("composition-guardrails-rules")).toHaveTextContent("1 never, 1 a person decides, 0 allowed");
    expect(section.getByTestId("composition-guardrails-default")).toHaveTextContent("a person decides");
    expect(section.getByTestId("composition-guardrails-content")).toHaveTextContent("Prompt injection: block · Personal data: mask (email)");
    expect(section.getByTestId("composition-guardrails-network")).toHaveTextContent("only docs.example.com");
    expect(section.getByTestId("composition-guardrails-link")).toHaveAttribute("href", "/agents/architect?tab=guardrails");
  });

  it("says plainly when the version writes none, in Composition and on the tab", () => {
    composition({ instructions: "x" } as AgentSpec);
    expect(screen.getByTestId("composition-guardrails-none")).toBeTruthy();
    render(<AgentOwnGuardrails spec={{ instructions: "x" } as AgentSpec} />);
    expect(screen.getByTestId("own-guardrails-none")).toBeTruthy();
  });

  it("shows on the tab only what the organisation and the project add, the agent's own being shown above", () => {
    const access = { agent: "architect", version: 1, project: "dev" } as AgentAccess;
    const guardrails = {
      rules: [
        { effect: "deny", rule: "mcp:github/delete_*", level: "agent", source: "rule", locked: false },
        { effect: "deny", rule: "egress(*.evil.example)", level: "ceiling", source: "rule", locked: true },
      ],
      defaults: [{ name: "default", value: "ask", level: "agent", locked: false }],
      content: [
        { name: "injection", value: "block", level: "agent", locked: false },
        { name: "injection", value: "warn", level: "project", locked: false },
      ],
      limits: [],
    } as unknown as NonNullable<AgentAccess["guardrails"]>;
    render(<GuardrailsCard guardrails={guardrails} access={access} addedOnly />);
    const card = screen.getByTestId("access-guardrails");
    expect(within(card).queryAllByTestId("level-agent")).toHaveLength(0);
    expect(within(card).getAllByTestId("level-ceiling")).toHaveLength(1);
    expect(within(screen.getByTestId("guardrails-content")).getByText("Reported, not blocked")).toBeTruthy();
  });
});
