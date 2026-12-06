// SPDX-License-Identifier: Apache-2.0
// The French rendering of the assistants, the integrations and the library (ADR 0241). The expected texts are
// read from the French catalogue, so that no French is written here (ADR 0098), and each is checked to differ
// from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ConnectorCataloguePage from "@/app/connectors/types/page";
import { AssistantWorkspace } from "@/components/assistants/assistant-workspace";
import { InstallationStop } from "@/components/assistants/installation-stop";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import type { Assistant } from "@/lib/assistants-api";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { connectorCatalogue } from "@/mocks/data";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/connectors/types",
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const mocks = vi.hoisted(() => ({
  myAssistants: vi.fn(),
  memory: vi.fn(),
  delegations: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      connectorCatalogue: vi.fn(async () =>
        structuredClone(connectorCatalogue()),
      ),
    },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);

function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {ui}
    </QueryClientProvider>,
  );
}

/** Kept the same in French on purpose: a product or trade word French uses as is, a code, a unit. */
const SAME = new Set<string>([
  "assistants.common.assistants",
  "assistants.install.plugin",
  "assistants.install.assistant",
  "assistants.install.stable",
  "assistants.conversations.title",
  "assistants.list.org",
  "assistants.workspace.tabSources",
  "assistants.madeOf.agent",
  "assistants.madeOf.plugin",
  "assistants.events.url",
  "assistants.events.version",
  "assistants.tasks.cron",
  "assistants.detail.updateEyebrow",
  "assistants.detail.candidateEyebrow",
  "assistants.detail.assertions",
  "assistants.detail.agent",
  "assistants.detail.eyebrow",
  "assistants.panel.agents",
  "assistants.panel.client",
  "assistants.panel.clients",
  "assistants.a2a.workflow",
  "assistants.embed.conversation",
  "assistants.embed.message",
  "assistants.catalogue.count",
  "assistants.connectors.organisation",
  "assistants.connectors.scopeOrg",
  "assistants.connectors.secretsOne",
  "assistants.connectors.secretsMany",
  "assistants.connectors.actions",
  "assistants.mcp.licence",
  "assistants.mcp.detail.licence",
  "assistants.mcp.detail.transport",
  "assistants.plugins.title",
  "assistants.plugins.sources",
  "assistants.plugins.source",
  "assistants.plugins.instancesOne",
  "assistants.plugins.instancesMany",
  "assistants.plugins.instance",
  "assistants.plugins.index",
  "assistants.plugins.version",
]);

const invest = {
  org: "northwind",
  slug: "invest",
  name: "investment-assistant",
  display_name: "Investment assistant",
  status: "ready",
  memory_spaces: [{ name: "preferred_sources", scope: "user", kind: "facts" }],
  tasks: [],
  needs: [],
};

beforeEach(() => {
  window.localStorage.setItem(LOCALE_KEY, "fr");
  mocks.delegations.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [invest] });
  mocks.memory.mockResolvedValue({
    space: "preferred_sources",
    scope: "user",
    kind: "facts",
    writes: "agent_proposes",
    subjects: [],
  });
});
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the assistants' catalogue (ADR 0241)", () => {
  it("translates every key of the area, except the few kept the same on purpose", () => {
    const keys = (Object.keys(en) as Key[]).filter((key) =>
      key.startsWith("assistants."),
    );
    expect(keys.length).toBeGreaterThan(500);
    const untranslated = keys.filter(
      (key) => fr[key] === en[key] && !SAME.has(key),
    );
    expect(untranslated).toEqual([]);
  });
});

describe("an assistant's page, in French", () => {
  it("names its tabs and says what it remembers in French", async () => {
    wrap(<AssistantWorkspace org="northwind" slug="invest" />);
    expect(
      await screen.findByText(french("assistants.memory.intro")),
    ).toBeInTheDocument();
    for (const key of [
      "assistants.workspace.tabMemory",
      "assistants.workspace.tabAccounts",
      "assistants.workspace.tabTasks",
      "assistants.workspace.tabInbox",
    ] as const) {
      expect(
        screen.getByRole("tab", { name: french(key) }),
      ).toBeInTheDocument();
      expect(french(key)).not.toBe(english(key));
    }
    expect(
      screen.getByRole("button", {
        name: french("assistants.memory.exportAll"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", {
        name: french("assistants.workspace.allAssistants"),
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText(english("assistants.memory.intro"))).toBeNull();
  });
});

describe("stopping an assistant, in French", () => {
  it("says what a stop does and offers it in French", () => {
    wrap(
      <InstallationStop
        org="northwind"
        assistant={{ slug: "invest", status: "ready" } as Assistant}
      />,
    );
    expect(
      screen.getByRole("heading", { name: french("assistants.stop.title") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(french("assistants.stop.intro")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: french("assistants.stop.stopEllipsis"),
      }),
    ).toBeInTheDocument();
    expect(french("assistants.stop.intro")).not.toBe(
      english("assistants.stop.intro"),
    );
  });
});

describe("the connector types, in French", () => {
  it("titles the library, says what it is for and labels its search in French", async () => {
    wrap(<ConnectorCataloguePage />);
    expect(
      await screen.findByText(french("assistants.catalogue.connectorsTitle")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        name: french("assistants.connectors.title"),
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(french("assistants.catalogue.search")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: french("assistants.connectors.list"),
      }),
    ).toBeInTheDocument();
    for (const key of [
      "assistants.catalogue.connectorsTitle",
      "assistants.connectors.title",
      "assistants.catalogue.search",
    ] as const)
      expect(french(key)).not.toBe(english(key));
  });
});
