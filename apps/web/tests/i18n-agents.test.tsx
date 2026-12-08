// SPDX-License-Identifier: Apache-2.0
// The French rendering of the agents' and skills' screens (ADR 0241). The expected texts are read from the
// French catalogue, so that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AgentsPage from "@/app/agents/page";
import { ChannelBadges } from "@/components/agents/channels";
import { LifecyclePanel } from "@/components/agents/lifecycle";
import { scopeLabel, sourceLabel } from "@/components/agents/registry";
import { Findings, RiskBadge } from "@/components/skills/gate";
import { SkillTabs } from "@/components/skills/tabs";
import { api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import type { Agent } from "@/lib/types";
import { fakeAgentsPage } from "./fake-agents-server";

vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: null }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/agents",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      agentsPage: vi.fn(),
      agentMetricsList: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgAgentReleases: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      agentCatalogue: vi.fn().mockResolvedValue([]),
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
    },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);

/** The French text of a key, checked first to be a translation and not the English repeated. */
function frenchOf(key: Key, values?: Record<string, string | number>) {
  expect(french(key, values)).not.toBe(english(key, values));
  return french(key, values);
}

/** A resolution that runs a share of the work items on the candidate. */
const canary = { source: "canary" } as Parameters<typeof sourceLabel>[0];

const agent = (fields: Partial<Agent> = {}): Agent =>
  ({
    slug: "redacteur",
    kind: "internal",
    display_name: "redacteur",
    status: "active",
    latest_version: 2,
    owner: "lea@acme.dev",
    ...fields,
  }) as Agent;

function wrap(node: React.ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {node}
    </QueryClientProvider>,
  );
}

beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the agents' registry, in French", () => {
  it("names its filters, its columns and its gestures from the French catalogue", async () => {
    vi.mocked(api.agentsPage).mockImplementation(
      fakeAgentsPage([agent(), agent({ slug: "client", kind: "external" })]),
    );
    wrap(<AgentsPage />);
    await screen.findByTestId("agent-redacteur");
    expect(
      screen.getByRole("button", {
        name: frenchOf("agents.page.addFromCatalogue"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: frenchOf("agents.page.showRetired") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("searchbox", { name: frenchOf("dataTable.search") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: frenchOf("agents.page.runs") }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("agent-client")).toHaveTextContent(
      frenchOf("agents.page.external"),
    );
    expect(screen.getByTestId("agent-redacteur")).toHaveTextContent(
      frenchOf("agents.lifecycle.active"),
    );
  });
});

describe("an agent's channels and lifecycle, in French", () => {
  it("says where its revisions are", () => {
    render(
      <ChannelBadges
        agent={{
          stable_version: 4,
          candidate_version: 5,
          candidate_percent: 10,
          pending_release: null,
        }}
        pending
      />,
    );
    expect(screen.getByTestId("channel-production")).toHaveTextContent(
      frenchOf("agents.channels.production", { version: 4 }),
    );
    expect(screen.getByTestId("channel-testing")).toHaveTextContent(
      frenchOf("agents.channels.testingShare", { version: 5, percent: 10 }),
    );
    expect(screen.getByTestId("channel-pending")).toHaveTextContent(
      frenchOf("agents.channels.pending"),
    );
  });

  it("offers the moves of a deprecated agent and says what deprecated means", () => {
    wrap(
      <LifecyclePanel org="acme" agent={agent({ lifecycle: "deprecated" })} />,
    );
    const panel = screen.getByTestId("lifecycle");
    expect(panel).toHaveTextContent(frenchOf("agents.lifecycle.deprecated"));
    expect(panel).toHaveTextContent(
      frenchOf("agents.lifecycle.deprecatedNote"),
    );
    expect(panel).toHaveTextContent(frenchOf("agents.lifecycle.neverRan"));
    expect(
      screen.getByRole("button", {
        name: frenchOf("agents.lifecycle.reactivate"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: frenchOf("agents.lifecycle.retireEllipsis"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(frenchOf("agents.lifecycle.transferTo")),
    ).toBeInTheDocument();
  });

  it("lets a helper speak French when it is given the translator", () => {
    expect(scopeLabel("project", "dev", french)).toBe(
      frenchOf("agents.scope.projectNamed", { project: "dev" }),
    );
    expect(sourceLabel(canary, french)).toBe(frenchOf("agents.source.canary"));
    // Without a translator, a helper keeps the English its callers and tests read.
    expect(sourceLabel(canary)).toBe(english("agents.source.canary"));
  });
});

describe("the skills' gate, in French", () => {
  it("names the views, a risk tier, a pending review and an empty scan", () => {
    render(
      <>
        <SkillTabs active="library" />
        <RiskBadge risk="high" reviewStatus="pending_review" />
        <Findings findings={[]} />
      </>,
    );
    expect(
      screen.getByRole("link", {
        name: frenchOf("agents.skillTabs.installed"),
      }),
    ).toHaveAttribute("href", "/skills");
    expect(
      screen.getByRole("link", { name: frenchOf("agents.skillTabs.library") }),
    ).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("risk")).toHaveTextContent(
      frenchOf("agents.gate.risk.high"),
    );
    expect(screen.getByTestId("review")).toHaveTextContent(
      frenchOf("agents.gate.pendingReview"),
    );
    expect(
      screen.getByText(frenchOf("agents.gate.nothingFound")),
    ).toBeInTheDocument();
  });
});
