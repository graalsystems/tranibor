// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { cleanSpec } from "@/components/agents/builder";
import { ActorsPanel } from "@/components/workflows/actors-panel";
import { DraftProvider, useDraft } from "@/components/workflows/draft";
import { describeActor } from "@/components/workflows/document";
import { api } from "@/lib/api";
import type { Agent, AgentCatalogueEntry, WorkflowEditResult } from "@/lib/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
  updateConversation: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, workflowNamed: vi.fn(), validateWorkflow: vi.fn(), editWorkflow: vi.fn(), agents: vi.fn(), agentCatalogue: vi.fn() },
  };
});

const YAML = "apiVersion: tranibor/v1\nkind: Workflow\n";
const DOCUMENT = {
  apiVersion: "tranibor/v1",
  kind: "Workflow",
  metadata: { name: "support", version: 1 },
  actors: { writer: { type: "agent", role: "drafter", agent: "scribe" } },
  states: { inbox: { display: "Inbox" }, done: { display: "Done", terminal: true } },
  transitions: [{ id: "t1", from: "inbox", to: "done", by: "writer" }],
};

function wrapQuery(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}
function YamlProbe() {
  return <p data-testid="yaml">{useDraft().yaml}</p>;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
  vi.mocked(api.workflowNamed).mockResolvedValue({ name: "support", version: 1, yaml: YAML, is_active: true, json: DOCUMENT } as never);
  vi.mocked(api.validateWorkflow).mockResolvedValue({
    valid: true,
    errors: [],
    warnings: [],
    graph: { nodes: [], edges: [] },
    process: [],
    document: DOCUMENT,
  } as never);
  vi.mocked(api.editWorkflow).mockReset().mockResolvedValue({
    valid: true,
    errors: [],
    warnings: [],
    graph: { nodes: [], edges: [] },
    process: [],
    yaml: "after",
    diff: "+",
    inverse: [],
    notices: [],
  } as WorkflowEditResult);
  vi.mocked(api.agents).mockResolvedValue([] as Agent[]);
  vi.mocked(api.agentCatalogue).mockResolvedValue([] as AgentCatalogueEntry[]);
});

describe("the agent builder's effort", () => {
  it("writes a chosen effort into the spec, and writes nothing for auto", () => {
    expect(cleanSpec({ effort: "high" }).effort).toBe("high");
    expect(cleanSpec({ effort: "auto" } as never)).not.toHaveProperty("effort");
    expect(cleanSpec({})).not.toHaveProperty("effort");
  });
});

describe("a workflow agent step's effort", () => {
  it("is named in the actor's description", () => {
    expect(describeActor({ type: "agent", role: "drafter", agent: "scribe", effort: "low" } as never)).toContain("effort low");
  });

  it("is set by one typed operation from the actors panel", async () => {
    wrapQuery(
      <DraftProvider slug="support" name="support">
        <YamlProbe />
        <ActorsPanel org="acme" />
      </DraftProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("yaml")).toHaveTextContent("apiVersion"));
    fireEvent.click(screen.getByRole("button", { name: "Edit the actor writer" }));
    const form = screen.getByRole("form", { name: "Edit the agent writer" });
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(within(form).getByLabelText("Reasoning effort"), { target: { value: "high" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.editWorkflow).toHaveBeenCalledWith(YAML, [expect.objectContaining({ op: "set_actor", name: "writer", field: "effort", value: "high" })]),
    );
  });
});

describe("a conversation's effort", () => {
  const conversation = {
    id: "c1",
    title: "Rates",
    agent: "analyst",
    agent_version: 1,
    status: "open",
    turns: 0,
    cost_usd: 0,
    created_at: "2026-11-10T08:00:00Z",
    effort: "low",
    messages: [],
  };

  it("shows the stored choice and persists a new one through the route", async () => {
    mocks.updateConversation.mockResolvedValue({ ...conversation, effort: "max" });
    wrapQuery(<AskThread id="c1" conversation={conversation as never} />);
    // ADR 0361 §2: a pair that is no mode reads Custom; with one mode only, the menu is the exact effort.
    const chip = screen.getByRole("button", { name: "Mode: Custom · Default" });
    fireEvent.click(chip);
    expect(screen.getByRole("menuitemradio", { name: /^Low/ })).toBeChecked();
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Max/ }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("c1", { effort: "max" }));
    expect(screen.queryByRole("menuitemradio", { name: /^Max/ }), "the choice closes the popover").not.toBeInTheDocument();
  });

  it("sends null when the agent version's own effort is chosen again", async () => {
    mocks.updateConversation.mockResolvedValue({ ...conversation, effort: null });
    wrapQuery(<AskThread id="c1" conversation={conversation as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Mode: Custom · Default" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Default/ }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledWith("c1", { effort: null }));
  });
});
