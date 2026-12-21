// SPDX-License-Identifier: Apache-2.0
// The French rendering of the project pages and their settings (ADR 0241). The expected texts are read from the
// French catalogue, so that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import BoardPage from "@/app/p/[slug]/board/page";
import { DangerZoneSection } from "@/components/project-settings/danger-zone-section";
import { SETTINGS_GROUPS } from "@/components/project-settings/groups";
import { ReadinessPanel } from "@/components/project-settings/readiness-panel";
import { SettingsNav } from "@/components/project-settings/settings-nav";
import { api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import type { ProjectReadiness, ReadinessItem, WorkItemDto } from "@/lib/types";

let search = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/p/fon/board",
  useSearchParams: () => search,
}));

vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    orgs: [{ slug: "acme", currency: "EUR" }],
    me: {
      memberships: [
        { org: "acme", role: "project_owner", project_slug: "fon" },
      ],
    },
  }),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItems: vi.fn(),
      costs: vi
        .fn()
        .mockResolvedValue({ rows: [], total: { cost_usd: 0, cost_eur: 0 } }),
      workflows: vi.fn().mockResolvedValue([
        { name: "fon-access", version: 1, is_default: false, open_items: 1 },
        { name: "fon-support", version: 1, is_default: true, open_items: 1 },
      ]),
      workflowNamed: vi.fn((_slug: string, name: string) =>
        Promise.resolve({
          name,
          version: 1,
          yaml: `name: ${name}`,
          json: { metadata: {} },
        }),
      ),
      validateWorkflow: vi
        .fn()
        .mockResolvedValue({ valid: true, graph: { nodes: [], edges: [] } }),
      connectors: vi.fn().mockResolvedValue([]),
      projectReadiness: vi.fn(),
      project: vi.fn().mockResolvedValue({
        slug: "fon",
        name: "Fondation",
        status: "active",
      }),
    },
  };
});

const french = (
  key: keyof typeof en,
  values?: Record<string, string | number>,
) => translate("fr", key, values);

/** A key whose French is shown, and which is not its English. */
function frenchOf(
  key: keyof typeof en,
  values?: Record<string, string | number>,
): string {
  expect([key, fr[key]]).not.toEqual([key, en[key]]);
  return french(key, values);
}

function withClient(children: ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>,
  );
}

const params = Object.assign(Promise.resolve({ slug: "fon" }), {
  status: "fulfilled",
  value: { slug: "fon" },
});

beforeEach(() => {
  window.localStorage.setItem(LOCALE_KEY, "fr");
  search = new URLSearchParams();
});
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the project catalogue (ADR 0241)", () => {
  it("holds the project keys in both languages, translated but for the few kept on purpose", () => {
    const keys = (Object.keys(en) as (keyof typeof en)[]).filter((key) =>
      key.startsWith("project."),
    );
    expect(keys.length).toBeGreaterThan(500);
    const same = keys.filter((key) => fr[key] === en[key]);
    // A product word, a code or a word French shares: listed, so that a new one is a decision.
    expect(same.sort()).toEqual(
      [
        "project.action.argument",
        "project.groups.a2a",
        "project.groups.agents",
        "project.groups.notifications",
        "project.health.cell.born",
        "project.health.cell.decisions",
        "project.guardrails.permissions",
        "project.home.total",
        "project.notifications.title",
        "project.triggers.form.body",
        "project.triggers.form.when",
        "project.triggers.rules.type",
        "project.workflow.yaml",
        "project.yaml.validation",
      ].sort(),
    );
  });
});

describe("the board, in French", () => {
  it("names its workflows' switcher, the default and a workflow it does not have in French", async () => {
    search = new URLSearchParams("workflow=ghost");
    vi.mocked(api.workItems).mockResolvedValue({
      items: [] as WorkItemDto[],
      meta: { has_more: false },
    });
    withClient(<BoardPage params={params} />);
    const nav = await screen.findByRole("navigation", {
      name: frenchOf("project.board.switcherLabel"),
    });
    expect(
      within(nav).getByText(frenchOf("project.board.allWorkflows")),
    ).toBeInTheDocument();
    expect(
      await within(nav).findByText(frenchOf("project.board.default")),
    ).toBeInTheDocument();
    const missing = await screen.findByRole("link", {
      name: frenchOf("project.board.seeAll"),
    });
    const sentence = frenchOf("project.board.noWorkflow", {
      name: "ghost",
      all: frenchOf("project.board.seeAll"),
    });
    expect(
      missing.parentElement?.textContent?.replace(/\s+/g, " ").trim(),
    ).toContain(sentence);
  });
});

describe("the settings, in French", () => {
  it("lists the groups of the settings under their French names", () => {
    withClient(<SettingsNav slug="fon" />);
    const nav = screen.getByRole("navigation", {
      name: frenchOf("project.settings.groupsNav"),
    });
    expect(
      within(nav).getByText(frenchOf("project.settings.overview")),
    ).toBeInTheDocument();
    for (const group of SETTINGS_GROUPS.filter(
      (g) => fr[g.label] !== en[g.label],
    ))
      expect(within(nav).getByText(french(group.label))).toBeInTheDocument();
    expect(
      within(nav).getByText(frenchOf("project.groups.guardrails")),
    ).toBeInTheDocument();
  });

  it("counts what the project still lacks in French, and says whom to ask", async () => {
    const item = (
      id: string,
      section: ReadinessItem["section"],
      state: ReadinessItem["state"],
    ): ReadinessItem => ({
      id,
      section,
      title: `title of ${id}`,
      state,
      detail: `detail of ${id}`,
      fix: { by: "platform_operator" },
    });
    vi.mocked(api.projectReadiness).mockResolvedValue({
      ready: false,
      summary: { done: 1, check: 1, todo: 1 },
      items: [
        item("a", "general", "done"),
        item("b", "connections", "check"),
        item("c", "people", "todo"),
      ],
    } as ProjectReadiness);
    withClient(<ReadinessPanel slug="fon" />);
    const summary = await screen.findByTestId("readiness-summary");
    expect(summary.textContent).toBe(
      frenchOf("project.readiness.summary", { done: 1, total: 3 }) +
        frenchOf("project.readiness.toCheck", { count: 1 }),
    );
    expect(
      screen.getByText(frenchOf("project.readiness.todoCount", { count: 1 })),
    ).toBeInTheDocument();
    expect(screen.getByTestId("readiness-item-c").textContent).toContain(
      frenchOf("project.readiness.askOperator"),
    );
    expect(
      screen.getByText(frenchOf("project.groups.people")),
    ).toBeInTheDocument();
  });

  it("asks before suspending or archiving, in French", async () => {
    withClient(<DangerZoneSection slug="fon" />);
    expect(
      screen.getByRole("heading", { name: frenchOf("project.danger.title") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(frenchOf("project.danger.lead")),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(frenchOf("project.danger.card")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: frenchOf("project.danger.suspend") }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: frenchOf("project.danger.archive") }),
    ).toBeInTheDocument();
  });
});
