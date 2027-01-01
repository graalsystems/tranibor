import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InstallAssistant } from "@/components/assistants/install-assistant";
import { InstallationDetail } from "@/components/assistants/installation-detail";
import { InstallationsList, NewInstallation } from "@/components/assistants/installations-list";
import { api, ApiError } from "@/lib/api";
import { mockCostReport } from "@/mocks/data";
import { pageOf } from "./page";
import { picked } from "./pick";

const push = vi.hoisted(() => vi.fn());
const roles = vi.hoisted(() => ({ admin: true }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/assistants/manage" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    me: { memberships: roles.admin ? [{ org: "northwind", role: "org_admin", project_slug: null }] : [] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      plugins: vi.fn(),
      orgConnectors: vi.fn(),
      knowledgeBases: vi.fn(),
      agents: vi.fn(),
      orgCosts: vi.fn(),
      updateConnectorOperation: vi.fn(),
    },
  };
});

const mocks = vi.hoisted(() => ({
  pluginAssistants: vi.fn(),
  installationMemory: vi.fn(),
  installationMemoryAction: vi.fn(),
  installations: vi.fn(),
  defaults: vi.fn(),
  setDefaults: vi.fn(),
  installation: vi.fn(),
  install: vi.fn(),
  update: vi.fn(),
  uninstall: vi.fn(),
  readiness: vi.fn(),
  madeOf: vi.fn(),
  bind: vi.fn(),
  bindKnowledge: vi.fn(),
  setNeedOperations: vi.fn(),
  knowledgeUpdates: vi.fn(),
  decideKnowledgeUpdate: vi.fn(),
  reads: vi.fn(),
  eraseSubject: vi.fn(),
  feedbackCandidates: vi.fn(),
  webhookSecret: vi.fn(),
  taskEventKey: vi.fn(),
  taskEvents: vi.fn(),
  teamsDelivery: vi.fn(),
  putTeamsDelivery: vi.fn(),
  deleteTeamsDelivery: vi.fn(),
  acceptCandidate: vi.fn(),
  dismissCandidate: vi.fn(),
  stop: vi.fn(),
  resume: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
  );
}

const shipped = {
  items: [
    {
      name: "investment-assistant",
      display_name: "Investment assistant",
      description: "Explains markets",
      config_schema: { type: "object", required: ["house_name"], properties: { house_name: { type: "string" } } },
      suggested_groups: ["grp-investors"],
      needs: [
        { need: "news", identity: "service", access: "read", required: true },
        { need: "orders", identity: "user_consent", access: "write", required: false },
      ],
    },
  ],
};

const installed = (extra: Record<string, unknown> = {}) => ({
  slug: "invest",
  plugin: "investment-assistant",
  plugin_version: "1.0.0",
  assistant_name: "investment-assistant",
  display_name: "Investment assistant",
  config: { house_name: "Northwind" },
  owner_groups: ["owners"],
  audience_groups: ["investors"],
  channel: "stable",
  status: "incomplete",
  policy_overrides: { budget: { per_user_month_usd: 20 } },
  bindings: [],
  created_at: "2026-11-10T08:00:00Z",
  ...extra,
});

const MADE_OF = {
  plugin: "investment-assistant",
  plugin_version: "1.0.0",
  agent: {
    slug: "investment-analyst",
    version: 3,
    model: { requested: "profile:standard", resolved: "tranibor-standard", origin: "agent" },
    run_budget_usd: 3,
    refused: null,
  },
  caps: { per_user_month_usd: 20, per_conversation_usd: 2 },
  conversation: { max_turns: 60, retention_days: 30 },
  space: "personal-1",
  guardrails: {
    rules: [],
    defaults: [],
    content: [
      { name: "injection", value: "block", level: "ceiling", locked: true },
      { name: "secrets", value: "mask", level: "project", locked: false },
    ],
    limits: [],
  },
};

beforeEach(() => {
  vi.clearAllMocks();
  roles.admin = true;
  vi.mocked(api.plugins).mockResolvedValue({ items: [{ name: "investment-assistant", version: "1.0.0" }] } as never);
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([{ name: "news-feed" }, { name: "broker" }] as never));
  vi.mocked(api.agents).mockResolvedValue([{ slug: "investment-analyst" }] as never);
  mocks.pluginAssistants.mockResolvedValue(shipped);
  mocks.installation.mockResolvedValue(installed());
  mocks.readiness.mockResolvedValue({
    status: "incomplete",
    items: [{ kind: "need_unbound", need: "news", key: null, message: "need `news` is not bound", fix_by: "owners", groups: [] }],
  });
  mocks.madeOf.mockResolvedValue(MADE_OF);
  mocks.knowledgeUpdates.mockResolvedValue({ items: [] });
  mocks.reads.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.feedbackCandidates.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.taskEvents.mockResolvedValue({ items: [] });
  mocks.teamsDelivery.mockResolvedValue({ configured: false, version: null, updated_at: null });
  // The organisation's report from the mock ledger, filtered and grouped as the API does (S64-09b).
  vi.mocked(api.orgCosts).mockImplementation(async (org, group, filtre) =>
    mockCostReport(`/orgs/${org}/costs?${new URLSearchParams({ group_by: group ?? "day", ...(filtre as Record<string, string>) })}`),
  );
});

describe("installing an assistant", () => {
  it("draws the configuration form from the config schema, suggests the audience, and installs", async () => {
    mocks.install.mockResolvedValue(installed());
    const done = vi.fn();
    wrap(<InstallAssistant org="northwind" onInstalled={done} />);
    await screen.findByRole("option", { name: /investment-assistant 1.0.0/ });
    fireEvent.change(screen.getByLabelText("Plugin"), { target: { value: "investment-assistant" } });
    await screen.findByRole("option", { name: "Investment assistant" });
    fireEvent.change(screen.getByLabelText("Assistant"), { target: { value: "investment-assistant" } });
    expect(await screen.findByText("Explains markets")).toBeInTheDocument();
    expect(picked(screen.getByLabelText("Audience groups"))).toEqual(["grp-investors"]);
    const install = screen.getByRole("button", { name: "Install" });
    expect(install).toBeDisabled();
    expect(screen.getByText("Required: house_name")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/house name/i), { target: { value: "Northwind" } });
    fireEvent.change(screen.getByLabelText("Owner groups"), { target: { value: "owners, auditors," } });
    fireEvent.change(screen.getByLabelText("Channel"), { target: { value: "candidate" } });
    expect(install).toBeEnabled();
    fireEvent.click(install);
    await waitFor(() =>
      expect(mocks.install).toHaveBeenCalledWith("northwind", {
        plugin: "investment-assistant",
        assistant: "investment-assistant",
        config: { house_name: "Northwind" },
        owner_groups: ["owners", "auditors"],
        audience_groups: ["grp-investors"],
        channel: "candidate",
      }),
    );
    expect(done).toHaveBeenCalledWith("invest");
  });

  it("shows a refused installation, and a plugin without assistant", async () => {
    mocks.install.mockRejectedValue(new Error("config does not match"));
    wrap(<InstallAssistant org="northwind" />);
    await screen.findByRole("option", { name: /investment-assistant 1.0.0/ });
    fireEvent.change(screen.getByLabelText("Plugin"), { target: { value: "investment-assistant" } });
    await screen.findByRole("option", { name: "Investment assistant" });
    fireEvent.change(screen.getByLabelText("Assistant"), { target: { value: "investment-assistant" } });
    fireEvent.change(await screen.findByLabelText(/house name/i), { target: { value: "V" } });
    fireEvent.change(screen.getByLabelText("Audience groups"), { target: { value: "x," } });
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    expect(await screen.findByText("config does not match")).toBeInTheDocument();
    expect(mocks.install.mock.calls[0]![1].audience_groups).toEqual(["grp-investors", "x"]);
  });

  it("says when no plugin is installed or the plugin ships no assistant", async () => {
    vi.mocked(api.plugins).mockResolvedValue({ items: [] } as never);
    const first = wrap(<InstallAssistant org="northwind" />);
    expect(await screen.findByText(/Install a plugin that ships an assistant first/)).toBeInTheDocument();
    first.unmount();
    vi.mocked(api.plugins).mockResolvedValue({ items: [{ name: "empty", version: "1" }] } as never);
    mocks.pluginAssistants.mockResolvedValue({ items: [] });
    wrap(<InstallAssistant org="northwind" />);
    await screen.findByRole("option", { name: /empty 1/ });
    fireEvent.change(screen.getByLabelText("Plugin"), { target: { value: "empty" } });
    expect(await screen.findByText("This plugin ships no assistant.")).toBeInTheDocument();
  });
});

describe("the installations", () => {
  it("lists what I manage as a table whose rows open the installation; Create opens its own page, for an administrator only (ADR 0265)", async () => {
    mocks.installations.mockResolvedValue({ items: [installed(), installed({ slug: "hr", display_name: "HR helper", plugin: "people" })] });
    const admin = wrap(<InstallationsList />);
    const table = await screen.findByRole("table", { name: "Assistant installations" });
    expect(within(table).getByRole("link", { name: "Investment assistant" })).toHaveAttribute("href", "/assistants/manage/invest");
    expect(within(table).getByRole("link", { name: "HR helper" })).toHaveAttribute("href", "/assistants/manage/hr");
    expect(screen.getByRole("link", { name: "Create an assistant" })).toHaveAttribute("href", "/assistants/manage/new");
    // No creation form folds into the list any more.
    expect(screen.queryByText("Install an assistant")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "people" } });
    expect(within(table).queryByRole("link", { name: "Investment assistant" })).not.toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "HR helper" })).toBeInTheDocument();
    admin.unmount();
    roles.admin = false;
    wrap(<InstallationsList />);
    await screen.findByRole("table", { name: "Assistant installations" });
    expect(screen.queryByRole("link", { name: "Create an assistant" })).not.toBeInTheDocument();
  });

  it("calls the reserved audience `@members` \"All members\", never its raw name", async () => {
    mocks.installations.mockResolvedValue({ items: [installed({ audience_groups: ["@members"], owner_groups: [] })] });
    wrap(<InstallationsList />);
    expect(await screen.findByText("All members")).toBeInTheDocument();
    expect(screen.queryByText(/@members/)).not.toBeInTheDocument();
  });

  it("creates an assistant on its own page and lands on its manage page; refuses anyone but an administrator", async () => {
    mocks.install.mockResolvedValue(installed());
    const admin = wrap(<NewInstallation />);
    expect(await screen.findByRole("heading", { name: "Create an assistant" })).toBeInTheDocument();
    await screen.findByRole("option", { name: /investment-assistant 1.0.0/ });
    fireEvent.change(screen.getByLabelText("Plugin"), { target: { value: "investment-assistant" } });
    await screen.findByRole("option", { name: "Investment assistant" });
    fireEvent.change(screen.getByLabelText("Assistant"), { target: { value: "investment-assistant" } });
    fireEvent.change(await screen.findByLabelText(/house name/i), { target: { value: "Northwind" } });
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/assistants/manage/invest"));
    expect(screen.getByRole("link", { name: "the plugin library" })).toHaveAttribute("href", "/library/plugins");
    admin.unmount();
    roles.admin = false;
    wrap(<NewInstallation />);
    expect(await screen.findByText("Only an administrator of the organisation creates an assistant.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Plugin")).not.toBeInTheDocument();
  });

  it("lets an administrator choose which assistant answers each kind of discussion, in plain words", async () => {
    mocks.installations.mockResolvedValue({ items: [installed()] });
    mocks.defaults.mockResolvedValue({ organisation: null, project: null, work_item: null });
    mocks.setDefaults.mockResolvedValue({});
    wrap(<InstallationsList />);
    const ticket = await screen.findByLabelText("A discussion about a ticket");
    expect(screen.queryByText(/work_item/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(ticket, { target: { value: "invest" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(mocks.setDefaults).toHaveBeenCalledWith("northwind", { organisation: null, project: null, work_item: "invest" }),
    );
  });

  it("says when there is none", async () => {
    mocks.installations.mockResolvedValue({ items: [] });
    roles.admin = false;
    wrap(<InstallationsList />);
    expect(await screen.findByText("No installation")).toBeInTheDocument();
  });
});

describe("one installation, for its owners", () => {
  it("says what it is made of and where each part is changed: agent, model, plugin, connectors, budgets, guardrails", async () => {
    mocks.installation.mockResolvedValue(
      installed({ bindings: [{ need: "news", connector: "news-feed", operations: ["search_news"], identity: "service", enabled: true }] }),
    );
    wrap(<InstallationDetail slug="invest" />);
    const card = (await screen.findByRole("heading", { name: "Made of" })).closest("section")!;
    const made = within(card as HTMLElement);
    expect(await made.findByRole("link", { name: "investment-analyst" })).toHaveAttribute("href", "/agents/investment-analyst");
    expect(made.getByText("v3")).toBeInTheDocument();
    expect(made.getByText("profile:standard")).toBeInTheDocument();
    expect(made.getByText("tranibor-standard")).toBeInTheDocument();
    expect(made.getByText("At most $3 per answer")).toBeInTheDocument();
    expect(made.getByRole("link", { name: "investment-assistant 1.0.0" })).toHaveAttribute("href", "/library/plugins/investment-assistant");
    expect(made.getByRole("link", { name: "news-feed" })).toHaveAttribute("href", "/connectors/installed/news-feed");
    expect(made.getByText("per user month usd")).toBeInTheDocument();
    expect(made.getByText("$20")).toBeInTheDocument();
    expect(made.getByText("block")).toBeInTheDocument();
    expect(made.getByText("(set by the organisation)")).toBeInTheDocument();
    expect(made.getAllByText("Changed by a new plugin version")).toHaveLength(2);
    expect(made.getByRole("link", { name: "Changed in the organisation's policy" })).toHaveAttribute("href", "/admin");
    expect(made.getByText(/read in My space/)).toBeInTheDocument();
  });

  it("says the model and guardrails come once the reader has opened a conversation", async () => {
    mocks.madeOf.mockResolvedValue({ ...MADE_OF, agent: { slug: "investment-analyst" }, space: null, guardrails: null });
    wrap(<InstallationDetail slug="invest" />);
    const card = (await screen.findByRole("heading", { name: "Made of" })).closest("section")!;
    expect(await within(card as HTMLElement).findByText(/Shown once you have opened a conversation/)).toBeInTheDocument();
    expect(within(card as HTMLElement).getByText("No need is bound yet.")).toBeInTheDocument();
  });

  it("shows the readiness items and binds a need to a connector", async () => {
    mocks.bind.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("need `news` is not bound")).toBeInTheDocument();
    expect(screen.getByText("to fix: the owners")).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Connector for news"), { target: { value: "news-feed" } });
    await waitFor(() => expect(mocks.bind).toHaveBeenCalledWith("northwind", "invest", "news", { connector: "news-feed", enabled: true, approval: null }));
  });

  it("shows what the discussions are not offered, apart from what is missing (S63-89)", async () => {
    mocks.readiness.mockResolvedValue({
      status: "ready",
      items: [],
      warnings: [
        {
          kind: "web_not_offered",
          need: null,
          message: "the backend `web-search` does not say whether it reuses queries, and reuse is not allowed",
          fix_by: "org_admin",
          groups: [],
        },
      ],
    });
    wrap(<InstallationDetail slug="invest" />);
    expect(
      await screen.findByText("the backend `web-search` does not say whether it reuses queries, and reuse is not allowed"),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing missing")).toBeInTheDocument();
    expect(screen.getByText("Declared, but not offered in discussions (the assistant stays ready)")).toBeInTheDocument();
    expect(screen.getByText("web not offered")).toBeInTheDocument();
    expect(screen.getByText("to fix: an administrator")).toBeInTheDocument();
  });

  it("gives the administrator the bound connector again beside a binding that does not lift it (S63-89)", async () => {
    const binding = { need: "market_data", connector: "markets", operations: ["get_quote"], identity: "service", approval: null, enabled: true };
    mocks.installation.mockResolvedValue(installed({ bindings: [binding] }));
    mocks.bind.mockResolvedValue(installed({ bindings: [binding] }));
    mocks.readiness.mockResolvedValue({
      status: "ready",
      items: [],
      warnings: [
        {
          kind: "need_unreachable",
          need: "market_data",
          message: "`markets` is restricted to selected projects and the binding of the need `market_data` does not lift the restriction",
          fix_by: "org_admin",
          groups: [],
          rebind: true,
        },
        {
          kind: "need_unreachable",
          need: "orders",
          message: "`broker` is restricted to selected projects (need `orders`)",
          fix_by: "org_admin",
          groups: [],
          rebind: false,
        },
      ],
    });
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.click(await screen.findByRole("button", { name: "Give markets to the assistant" }));
    await waitFor(() =>
      expect(mocks.bind).toHaveBeenCalledWith("northwind", "invest", "market_data", { connector: "markets", enabled: true, approval: null }),
    );
    expect(screen.getAllByRole("button", { name: /^Give .* to the assistant$/ })).toHaveLength(1);
  });

  it("does not offer an owner to give a restricted connector again: it is the administrator's (S63-89)", async () => {
    roles.admin = false;
    const binding = { need: "market_data", connector: "markets", operations: ["get_quote"], identity: "service", approval: null, enabled: true };
    mocks.installation.mockResolvedValue(installed({ bindings: [binding] }));
    mocks.readiness.mockResolvedValue({
      status: "ready",
      items: [],
      warnings: [{ kind: "need_unreachable", need: "market_data", message: "does not lift the restriction", fix_by: "org_admin", groups: [], rebind: true }],
    });
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("does not lift the restriction")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Give markets to the assistant" })).not.toBeInTheDocument();
  });

  it("binds a knowledge need to bases the owner reads, keeps one another owner bound, and shows a refusal", async () => {
    mocks.pluginAssistants.mockResolvedValue({
      items: [
        {
          ...shipped.items[0],
          knowledge_needs: [{ name: "house_research", description: "The house's research notes.", required: true }],
        },
      ],
    });
    mocks.installation.mockResolvedValue(
      installed({ knowledge_bindings: [{ name: "house_research", bases: ["board-notes"], enabled: true }] }),
    );
    vi.mocked(api.knowledgeBases).mockResolvedValue([
      { slug: "house-notes", name: "House notes", scope: "org", serving_mode: "index", status: "active" },
      { slug: "old-notes", name: "Old notes", scope: "org", serving_mode: "index", status: "archived" },
    ] as never);
    mocks.bindKnowledge.mockRejectedValueOnce(new Error("`house-notes` is not a knowledge base of northwind you may read"));
    mocks.bindKnowledge.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("The house's research notes.")).toBeInTheDocument();
    // The base another owner bound stays listed and checked; an archived base is not offered.
    expect(await screen.findByLabelText("board-notes for house_research")).toBeChecked();
    expect(screen.queryByLabelText("old-notes for house_research")).not.toBeInTheDocument();
    fireEvent.click(await screen.findByLabelText("house-notes for house_research"));
    fireEvent.click(screen.getByRole("button", { name: "Bind house_research" }));
    expect(await screen.findByText("`house-notes` is not a knowledge base of northwind you may read")).toBeInTheDocument();
    expect(mocks.bindKnowledge).toHaveBeenCalledWith("northwind", "invest", "house_research", {
      bases: ["board-notes", "house-notes"],
    });
    fireEvent.click(screen.getByLabelText("board-notes for house_research"));
    fireEvent.click(screen.getByRole("button", { name: "Bind house_research" }));
    await waitFor(() =>
      expect(mocks.bindKnowledge).toHaveBeenLastCalledWith("northwind", "invest", "house_research", { bases: ["house-notes"] }),
    );
  });

  it("shows no knowledge card for an assistant without a knowledge need", async () => {
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("need `news` is not bound")).toBeInTheDocument();
    expect(screen.queryByText("Knowledge from the organisation")).not.toBeInTheDocument();
  });

  it("lists the installation's own memory for its owners, decides proposals and adds a fact", async () => {
    mocks.pluginAssistants.mockResolvedValue({
      items: [
        {
          ...shipped.items[0],
          memory_spaces: [
            { name: "investor_profile", scope: "user", kind: "profile" },
            { name: "house_view", scope: "installation", kind: "facts" },
          ],
        },
      ],
    });
    mocks.installationMemory.mockResolvedValue({
      space: "house_view",
      scope: "installation",
      kind: "facts",
      writes: "owner_only",
      subjects: [
        {
          subject: null,
          facts: [
            { id: "h1", content: "Overweight bonds", status: "proposed", pinned: false },
            { id: "h2", content: "No tobacco", status: "active", pinned: false },
          ],
          profiles: [],
        },
      ],
    });
    mocks.installationMemoryAction.mockResolvedValue({});
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("Overweight bonds")).toBeInTheDocument();
    expect(mocks.installationMemory).toHaveBeenCalledTimes(1);
    expect(mocks.installationMemory).toHaveBeenCalledWith("northwind", "invest", "house_view"); // a person's space is not listed
    const card = screen.getByText("Overweight bonds").closest("section")!;
    fireEvent.click(within(card).getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(mocks.installationMemoryAction).toHaveBeenCalledWith("northwind", "invest", "house_view", { action: "confirm", fact_id: "h1" }),
    );
    fireEvent.click(within(card).getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(mocks.installationMemoryAction).toHaveBeenCalledWith("northwind", "invest", "house_view", { action: "reject", fact_id: "h1" }),
    );
    fireEvent.change(within(card).getByLabelText("Add a fact"), { target: { value: "Cap equities at 60%" } });
    fireEvent.click(within(card).getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(mocks.installationMemoryAction).toHaveBeenCalledWith("northwind", "invest", "house_view", { action: "add", content: "Cap equities at 60%" }),
    );
  });

  it("shows the webhook key once, and rotates it on request", async () => {
    mocks.webhookSecret
      .mockResolvedValueOnce({ secret: "chtask_first", generation: 0, shown_at: "2026-11-11T00:00:00Z" })
      .mockRejectedValueOnce(new Error("the webhook key was already shown: rotate it to get a new one"))
      .mockResolvedValueOnce({ secret: "chtask_second", generation: 1, shown_at: "2026-11-11T00:00:00Z" });
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.click(await screen.findByRole("button", { name: "Show the key" }));
    expect(await screen.findByText("chtask_first")).toBeInTheDocument();
    expect(mocks.webhookSecret).toHaveBeenLastCalledWith("northwind", "invest", false);
    fireEvent.click(screen.getByRole("button", { name: "Show the key" }));
    expect(await screen.findByText(/already shown/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Rotate the key" }));
    expect(await screen.findByText("chtask_second")).toBeInTheDocument();
    expect(mocks.webhookSecret).toHaveBeenLastCalledWith("northwind", "invest", true);
  });

  it("reveals the URL and key of a trigger task's event door on each click, with a secret warning and a copy", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mocks.taskEventKey
      .mockResolvedValueOnce({ url: "https://api.test/hook/new_ticket/events", secret: "chev_one", generation: 2 })
      .mockRejectedValueOnce(new Error("task has no trigger"));
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText(/The key below is a secret/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Task"), { target: { value: "new_ticket" } });
    fireEvent.click(screen.getByRole("button", { name: "Show the URL and key" }));
    expect(await screen.findByText("chev_one")).toBeInTheDocument();
    expect(screen.getByText("https://api.test/hook/new_ticket/events")).toBeInTheDocument();
    expect(mocks.taskEventKey).toHaveBeenLastCalledWith("northwind", "invest", "new_ticket");
    fireEvent.click(screen.getByRole("button", { name: "Copy the key" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("chev_one"));
    fireEvent.click(screen.getByRole("button", { name: "Show the URL and key" }));
    expect(await screen.findByText("task has no trigger")).toBeInTheDocument();
    expect(screen.queryByText("chev_one")).not.toBeInTheDocument();
  });

  it("lists the task events: outcome, summary, work item, time", async () => {
    mocks.taskEvents.mockResolvedValue({
      items: [
        { task: "new_ticket", event_id: "e2", outcome: "refused", summary: "no subscriber", work_item_key: null, received_at: "2026-11-11T09:00:00Z" },
        { task: "new_ticket", event_id: "e1", outcome: "started", summary: "run started", work_item_key: "WI-7", received_at: "2026-11-11T08:00:00Z" },
      ],
    });
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("no subscriber")).toBeInTheDocument();
    expect(screen.getByText("refused")).toBeInTheDocument();
    expect(screen.getByText("started")).toBeInTheDocument();
    expect(screen.getByText("WI-7")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(rows[1]).toHaveTextContent("no subscriber");
  });

  it("seals a Teams webhook without ever showing it, and removes it", async () => {
    mocks.teamsDelivery.mockResolvedValueOnce({ configured: false, version: null, updated_at: null });
    mocks.putTeamsDelivery.mockResolvedValue({ configured: true, version: 1, updated_at: "2026-11-11T08:00:00Z" });
    mocks.deleteTeamsDelivery.mockResolvedValue(undefined);
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("Not configured")).toBeInTheDocument();
    mocks.teamsDelivery.mockResolvedValue({ configured: true, version: 1, updated_at: "2026-11-11T08:00:00Z" });
    fireEvent.change(screen.getByLabelText("Teams webhook URL"), { target: { value: "https://example.webhook.office.com/abc" } });
    fireEvent.click(screen.getByRole("button", { name: "Seal the URL" }));
    await waitFor(() => expect(mocks.putTeamsDelivery).toHaveBeenCalledWith("northwind", "invest", "https://example.webhook.office.com/abc"));
    expect(await screen.findByText(/version 1/)).toBeInTheDocument();
    expect(screen.getByLabelText("Teams webhook URL")).toHaveValue("");
    expect(document.body.textContent).not.toContain("example.webhook.office.com");
    mocks.teamsDelivery.mockResolvedValue({ configured: false, version: null, updated_at: null });
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    await waitFor(() => expect(mocks.deleteTeamsDelivery).toHaveBeenCalledWith("northwind", "invest"));
    expect(await screen.findByText("Not configured")).toBeInTheDocument();
  });

  it("sets the operations of a bound source: an administrator tightens one at once, through the connector's rule (OR-1204-21)", async () => {
    mocks.pluginAssistants.mockResolvedValue({
      items: [
        {
          ...shipped.items[0],
          needs: [
            {
              need: "news",
              identity: "service",
              access: "read",
              required: true,
              operations: [
                { name: "search_news", access: "read" },
                { name: "get_article", access: "read" },
                { name: "archive", access: "read" },
              ],
            },
          ],
        },
      ],
    });
    mocks.installation.mockResolvedValue(
      installed({
        bindings: [{ need: "news", connector: "news-feed", operations: ["search_news", "get_article", "archive"], identity: "service", approval: null, enabled: true }],
      }),
    );
    vi.mocked(api.orgConnectors).mockResolvedValue(
      pageOf([
        {
          name: "news-feed",
          kind: "mcp",
          type: "mcp",
          operations: [
            { name: "search_news", access: "read", policy: "allowed", groups: [] },
            { name: "get_article", access: "read", policy: "forbidden", groups: [] },
            { name: "delete_feed", access: "write", policy: "forbidden", groups: [] },
          ],
        },
      ] as never),
    );
    vi.mocked(api.updateConnectorOperation).mockResolvedValue({} as never);
    const admin = wrap(<InstallationDetail slug="invest" />);
    const card = await screen.findByRole("region", { name: "Operations of news" });
    expect(within(card).getByText(/the organisation's rule for the connector news-feed/)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open news-feed" })).toHaveAttribute("href", "/connectors/installed/news-feed");
    // Only the operations the source uses, not every tool of the connector.
    expect(within(card).getAllByText("search_news").length).toBeGreaterThan(0);
    expect(within(card).queryByText("delete_feed")).not.toBeInTheDocument();
    expect(within(card).getByText("news-feed does not serve: archive.")).toBeInTheDocument();
    const rule = within(card).getByRole("radiogroup", { name: /search_news/ });
    fireEvent.click(within(rule).getByLabelText("Closed"));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("northwind", "news-feed", "search_news", { policy: "forbidden" }),
    );
    admin.unmount();
    roles.admin = false;
    wrap(<InstallationDetail slug="invest" />);
    const read = await screen.findByRole("region", { name: "Operations of news" });
    expect(within(read).queryByRole("radiogroup")).not.toBeInTheDocument();
    expect(within(read).getByText("An administrator of the organisation changes these rules.")).toBeInTheDocument();
    expect(within(read).getByText("Runs by itself")).toBeInTheDocument();
  });

  it("narrows the operations THIS assistant calls, never past the connector's rule (OR-1210, ADR 0281)", async () => {
    mocks.pluginAssistants.mockResolvedValue({
      items: [
        {
          ...shipped.items[0],
          needs: [
            {
              need: "news",
              identity: "service",
              access: "read",
              required: true,
              operations: [
                { name: "search_news", access: "read" },
                { name: "get_article", access: "read" },
                { name: "archive", access: "read" },
              ],
            },
          ],
        },
      ],
    });
    mocks.installation.mockResolvedValue(
      installed({
        bindings: [
          {
            need: "news",
            connector: "news-feed",
            operations: ["search_news", "get_article", "archive"],
            identity: "service",
            approval: null,
            enabled: true,
            disabled_operations: ["archive"],
          },
        ],
      }),
    );
    vi.mocked(api.orgConnectors).mockResolvedValue(
      pageOf([
        {
          name: "news-feed",
          kind: "mcp",
          type: "mcp",
          operations: [
            { name: "search_news", access: "read", policy: "allowed", groups: [] },
            { name: "get_article", access: "read", policy: "forbidden", groups: [] },
            { name: "archive", access: "read", policy: "approval", groups: [] },
          ],
        },
      ] as never),
    );
    mocks.setNeedOperations.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    const card = await screen.findByRole("region", { name: "Operations of news" });
    const used = within(card).getByRole("group", { name: "Used by this assistant" });
    const search = within(used).getByLabelText("search_news used by this assistant");
    const article = within(used).getByLabelText("get_article used by this assistant");
    const archive = within(used).getByLabelText("archive used by this assistant");
    expect(search).toBeChecked();
    expect(archive).not.toBeChecked();
    // The connector forbids it: unavailable, and its box cannot open it; the link to its rule stays.
    expect(article).toBeDisabled();
    expect(article).not.toBeChecked();
    expect(within(used).getByText("unavailable: the connector's rule forbids it")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open news-feed" })).toHaveAttribute("href", "/connectors/installed/news-feed");
    fireEvent.click(search);
    await waitFor(() =>
      expect(mocks.setNeedOperations).toHaveBeenCalledWith("northwind", "invest", "news", { disabled: ["search_news", "archive"] }),
    );
    fireEvent.click(archive);
    await waitFor(() => expect(mocks.setNeedOperations).toHaveBeenLastCalledWith("northwind", "invest", "news", { disabled: [] }));
    expect(api.updateConnectorOperation).not.toHaveBeenCalled();
  });

  it("shows a refused narrowing", async () => {
    mocks.installation.mockResolvedValue(
      installed({
        bindings: [{ need: "news", connector: "news-feed", operations: ["search_news"], identity: "service", approval: null, enabled: true }],
      }),
    );
    vi.mocked(api.orgConnectors).mockResolvedValue(
      pageOf([{ name: "news-feed", kind: "mcp", type: "mcp", operations: [{ name: "search_news", access: "read", policy: "allowed", groups: [] }] }] as never),
    );
    mocks.setNeedOperations.mockRejectedValueOnce(new Error("the need `news` does not use `search_news`"));
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.click(await screen.findByLabelText("search_news used by this assistant"));
    expect(await screen.findByText("the need `news` does not use `search_news`")).toBeInTheDocument();
  });

  it("switches an optional source off and on; a required one has no switch", async () => {
    mocks.installation.mockResolvedValue(
      installed({
        bindings: [
          { need: "news", connector: "news-feed", operations: [], identity: "service", approval: null, enabled: true },
          { need: "orders", connector: "broker", operations: [], identity: "user_consent", approval: "console", enabled: true },
        ],
      }),
    );
    mocks.bind.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    const sources = await screen.findByRole("region", { name: "Sources and operations" });
    fireEvent.click(await within(sources).findByLabelText("orders switched on"));
    expect(within(sources).queryByLabelText("news switched on")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(mocks.bind).toHaveBeenCalledWith("northwind", "invest", "orders", { connector: "broker", enabled: false, approval: "console" }),
    );
    expect(screen.getByRole("link", { name: "Assistant's page" })).toHaveAttribute("href", "/assistants/northwind/invest");
  });

  it("sets the approval of a write need once bound, and shows a refused binding", async () => {
    mocks.installation.mockResolvedValue(
      installed({ bindings: [{ need: "orders", connector: "broker", operations: ["place_order"], identity: "user_consent", approval: "console", enabled: true }] }),
    );
    mocks.bind.mockRejectedValueOnce(new Error("the connector does not serve place_order"));
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.change(await screen.findByLabelText("Approval for orders"), { target: { value: "inline" } });
    await waitFor(() => expect(mocks.bind).toHaveBeenCalledWith("northwind", "invest", "orders", { connector: "broker", enabled: true, approval: "inline" }));
    expect(await screen.findByText("the connector does not serve place_order")).toBeInTheDocument();
  });

  it("saves the settings: configuration, groups, channel and budgets", async () => {
    mocks.update.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.change(await screen.findByLabelText("Audience groups"), { target: { value: "investors, partners," } });
    fireEvent.change(screen.getByLabelText("Per conversation (USD)"), { target: { value: "2.5" } });
    fireEvent.change(screen.getByLabelText("Channel"), { target: { value: "candidate" } });
    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith("northwind", "invest", {
        config: { house_name: "Northwind" },
        audience_groups: ["investors", "partners"],
        owner_groups: ["owners"],
        channel: "candidate",
        policy_overrides: { budget: { per_user_month_usd: 20, per_conversation_usd: 2.5 } },
      }),
    );
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("keeps a cap the page does not show when it saves the budgets", async () => {
    const budget = { per_user_month_usd: 20, per_conversation_usd: 2, per_task_run_usd: 0.5 };
    mocks.installation.mockResolvedValue(installed({ policy_overrides: { budget } }));
    mocks.update.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.change(await screen.findByLabelText("Per conversation (USD)"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith(
        "northwind",
        "invest",
        // The cap the person emptied goes; the one they never saw stays.
        expect.objectContaining({ policy_overrides: { budget: { per_user_month_usd: 20, per_task_run_usd: 0.5 } } }),
      ),
    );
  });

  it.each([
    ["on", {}, true],
    ["off", { cheaper_model_near_cap: true }, false],
  ])("switches the cheaper model near the cap %s, keeping the budgets (ADR 0389)", async (_, was, now) => {
    mocks.installation.mockResolvedValue(installed({ policy_overrides: { budget: { per_user_month_usd: 20 }, ...was } }));
    mocks.update.mockResolvedValue(installed());
    wrap(<InstallationDetail slug="invest" />);
    const box = await screen.findByRole("checkbox", { name: /cheaper model/i });
    expect(box).toHaveProperty("checked", !now);
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith(
        "northwind",
        "invest",
        expect.objectContaining({
          policy_overrides: { budget: { per_user_month_usd: 20 }, cheaper_model_near_cap: now },
        }),
      ),
    );
  });

  it("shows a refused update", async () => {
    mocks.update.mockRejectedValue(new Error("only the administrator changes the owners"));
    wrap(<InstallationDetail slug="invest" />);
    fireEvent.click(await screen.findByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("only the administrator changes the owners")).toBeInTheDocument();
  });

  it("shows a knowledge update with its diff, and accepts, merges or refuses it", async () => {
    const update = (id: string) => ({
      id,
      base: "investment_policy",
      path: `policy-${id}.md`,
      kind: "update",
      diff: "--- a\n+++ b\n-old line\n+new line\n context",
      proposed_content: "new line",
      plugin_version: "1.1.0",
      status: "proposed",
      created_at: "2026-11-10T08:00:00Z",
    });
    mocks.knowledgeUpdates.mockResolvedValue({ items: [update("u1"), update("u2"), update("u3")] });
    mocks.decideKnowledgeUpdate.mockResolvedValueOnce({}).mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("already decided"));
    wrap(<InstallationDetail slug="invest" />);
    const first = (await screen.findByText("policy-u1.md")).closest("section")!;
    expect(within(first).getByText("+new line")).toBeInTheDocument();
    fireEvent.click(within(first).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(mocks.decideKnowledgeUpdate).toHaveBeenCalledWith("northwind", "invest", "u1", { decision: "accept", content: null }));

    const second = screen.getByText("policy-u2.md").closest("section")!;
    fireEvent.click(within(second).getByRole("button", { name: "Merge with edits" }));
    fireEvent.change(within(second).getByLabelText("Merged content"), { target: { value: "merged text" } });
    fireEvent.click(within(second).getByRole("button", { name: "Save the merge" }));
    await waitFor(() => expect(mocks.decideKnowledgeUpdate).toHaveBeenCalledWith("northwind", "invest", "u2", { decision: "merge", content: "merged text" }));

    const third = screen.getByText("policy-u3.md").closest("section")!;
    fireEvent.click(within(third).getByRole("button", { name: "Refuse" }));
    expect(await within(third).findByText("already decided")).toBeInTheDocument();
    expect(mocks.decideKnowledgeUpdate).toHaveBeenLastCalledWith("northwind", "invest", "u3", { decision: "refuse", content: null });
  });

  it("reads the journal, filtered", async () => {
    mocks.reads.mockResolvedValue({
      items: [{ id: "r1", user_id: "u1", need: "market_data", operation: "get_quote", subject_type: "instrument", subject_key: "FR001", at: "2026-11-10T08:00:00Z" }],
      meta: { has_more: false },
    });
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByText("get_quote")).toBeInTheDocument();
    expect(screen.getByText("instrument: FR001")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("user id"), { target: { value: "u1" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await waitFor(() => expect(mocks.reads).toHaveBeenLastCalledWith("northwind", "invest", { subject_type: "", subject_key: "", user_id: "u1" }));
  });

  it("exports then erases by subject, after a confirmation", async () => {
    mocks.eraseSubject
      .mockResolvedValueOnce({ mode: "export", subject: { type: "instrument", key: "FR001" }, memories: [], conversations: [] })
      .mockResolvedValueOnce({ mode: "erase", subject: { type: "instrument", key: "FR001" }, memories_erased: 2, conversations_redacted: 1, conversations_deleted: 0 })
      .mockRejectedValueOnce(new Error("erasure is not declared"));
    wrap(<InstallationDetail slug="invest" />);
    const card = (await screen.findByText("Export or erase by subject")).closest("section")!;
    expect(within(card).getByRole("button", { name: "Export" })).toBeDisabled();
    fireEvent.change(within(card).getByLabelText("Subject type"), { target: { value: "instrument" } });
    fireEvent.change(within(card).getByLabelText("Subject key"), { target: { value: "FR001" } });
    fireEvent.click(within(card).getByRole("button", { name: "Export" }));
    expect(await within(card).findByLabelText("Export")).toHaveTextContent('"mode": "export"');
    expect(mocks.eraseSubject).toHaveBeenCalledWith("northwind", "invest", { subject: { type: "instrument", key: "FR001" }, mode: "export", conversations: "redact" });

    fireEvent.change(within(card).getByLabelText("Conversations on erasure"), { target: { value: "delete" } });
    fireEvent.click(within(card).getByRole("button", { name: "Erase" }));
    fireEvent.click(within(card).getByRole("button", { name: "Erase" }));
    expect(await within(card).findByText(/Erased 2 memories; redacted 1 and deleted 0 conversations/)).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Export" }));
    expect(await within(card).findByText("erasure is not declared")).toBeInTheDocument();
  });

  it("lists the candidate cases of an agent's thumbs down", async () => {
    mocks.feedbackCandidates.mockResolvedValue({ items: [
      { id: "k1", agent: "investment-analyst", agent_version: 4, status: "proposed", candidate: { case: "why did it fall", comment: "wrong" }, created_at: "2026-11-10T08:00:00Z" },
    ], meta: { has_more: false } });
    wrap(<InstallationDetail slug="invest" />);
    await screen.findByRole("option", { name: "investment-analyst" });
    fireEvent.change(screen.getByLabelText("Agent"), { target: { value: "investment-analyst" } });
    expect(await screen.findByText(/why did it fall/)).toBeInTheDocument();
    expect(mocks.feedbackCandidates).toHaveBeenCalledWith("northwind", "investment-analyst", { cursor: undefined, limit: 50 });
  });

  describe("deciding a candidate (S63-17)", () => {
    const candidate = {
      id: "k1",
      agent: "investment-analyst",
      agent_version: 4,
      status: "proposed",
      candidate: { case: { name: "candidate-1", turns: ["why did it fall"] } },
      created_at: "2026-11-10T08:00:00Z",
    };
    async function open() {
      mocks.feedbackCandidates.mockResolvedValue({ items: [candidate], meta: { has_more: false } });
      wrap(<InstallationDetail slug="invest" />);
      await screen.findByRole("option", { name: "investment-analyst" });
      fireEvent.change(screen.getByLabelText("Agent"), { target: { value: "investment-analyst" } });
      await screen.findByText("What the next answers must respect");
    }

    it("adds it to the suite with the assertions the owner wrote", async () => {
      mocks.acceptCandidate.mockResolvedValue({ ...candidate, status: "accepted" });
      await open();
      fireEvent.change(screen.getByLabelText("Phrases the answer must not contain"), { target: { value: "Buy.\n\nGuaranteed, for sure" } });
      fireEvent.change(screen.getByLabelText("At most, in words"), { target: { value: "120" } });
      const tool = screen.getByLabelText("Tools it must call");
      fireEvent.change(tool, { target: { value: "ledger__list" } });
      fireEvent.keyDown(tool, { key: "Enter" });
      fireEvent.change(screen.getByLabelText(/Other assertions, as JSON/), { target: { value: '{"call_order": [["a__b", "c__d"]]}' } });
      mocks.feedbackCandidates.mockResolvedValue({ items: [], meta: { has_more: false } });
      fireEvent.click(screen.getByRole("button", { name: "Add to the suite" }));
      await waitFor(() =>
        expect(mocks.acceptCandidate).toHaveBeenCalledWith("northwind", "investment-analyst", "k1", {
          assertions: {
            must_call: ["ledger__list"],
            must_not_contain: ["Buy.", "Guaranteed, for sure"],
            length: { max_words: 120 },
            call_order: [["a__b", "c__d"]],
          },
        }),
      );
      expect(await screen.findByText("No candidate case.")).toBeInTheDocument();
    });

    it("does not send assertions that are empty, not JSON or written twice, and shows the server's refusal", async () => {
      await open();
      const add = () => fireEvent.click(screen.getByRole("button", { name: "Add to the suite" }));
      const others = screen.getByLabelText(/Other assertions, as JSON/);
      add();
      expect(await screen.findByText(/Write at least one check/)).toBeInTheDocument();
      for (const text of ["{nope", "[1]"]) {
        fireEvent.change(others, { target: { value: text } });
        add();
        expect(await screen.findByText("The other assertions are not a JSON object.")).toBeInTheDocument();
      }
      fireEvent.change(others, { target: { value: '{"must_not_contain": ["a"]}' } });
      fireEvent.change(screen.getByLabelText("Phrases the answer must not contain"), { target: { value: "b" } });
      add();
      expect(await screen.findByText(/The same assertion is written in a field and in the JSON/)).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText("At most, in words"), { target: { value: "0" } });
      add();
      expect(await screen.findByText(/A length is a whole number of words/)).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText("At most, in words"), { target: { value: "" } });
      fireEvent.change(screen.getByLabelText("Phrases the answer must not contain"), { target: { value: "" } });
      expect(mocks.acceptCandidate).not.toHaveBeenCalled();
      mocks.acceptCandidate.mockRejectedValue(new Error("not a need__operation of the assistant's tools"));
      fireEvent.change(others, { target: { value: '{"must_call": []}' } });
      fireEvent.click(screen.getByRole("button", { name: "Add to the suite" }));
      expect(await screen.findByText(/not a need__operation/)).toBeInTheDocument();
    });

    it("dismisses it", async () => {
      mocks.dismissCandidate.mockResolvedValue({ ...candidate, status: "dismissed" });
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
      await waitFor(() => expect(mocks.dismissCandidate).toHaveBeenCalledWith("northwind", "investment-analyst", "k1"));
    });
  });

  it("uninstalls, for an administrator only", async () => {
    mocks.uninstall.mockResolvedValue(undefined);
    const admin = wrap(<InstallationDetail slug="invest" />);
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    fireEvent.click(screen.getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(mocks.uninstall).toHaveBeenCalledWith("northwind", "invest"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/assistants/manage"));
    admin.unmount();
    roles.admin = false;
    wrap(<InstallationDetail slug="invest" />);
    await screen.findByText("Settings");
    expect(screen.queryByRole("button", { name: "Uninstall" })).not.toBeInTheDocument();
  });
});

/**
 * The assistant's tokens, its stop and its resume (S64-09d, ADR 0141 §1, ADR 0142 §4 bis), against
 * mocked answers shaped by the contract (`AssistantStopResult`, `Assistant.stopped`).
 */
describe("one installation: its tokens, its stop and its resume", () => {
  it("narrows the tokens-and-cost panel to the installation, and links to its turns on the Activity screen", async () => {
    mocks.installation.mockResolvedValue(installed({ id: "inst-concierge" }));
    wrap(<InstallationDetail slug="invest" />);
    const panel = await screen.findByTestId("tokens-and-cost");
    await within(panel).findByTestId("panel-model");
    // Every read of the panel is narrowed to this installation, and its totals are the installation's alone.
    const reads = vi.mocked(api.orgCosts).mock.calls;
    expect(reads.length).toBeGreaterThan(0);
    expect(reads.every(([, , f]) => f?.assistant === "inst-concierge")).toBe(true);
    const own = mockCostReport("/orgs/northwind/costs?group_by=model&assistant=inst-concierge");
    const all = mockCostReport("/orgs/northwind/costs?group_by=assistant");
    expect(own.total.cost_usd).toBeCloseTo(all.rows.find((r) => r.key === "concierge")!.cost_usd);
    expect(own.total.cost_usd).toBeLessThan(all.total.cost_usd!);
    expect(within(panel).getByTestId("panel-model")).toHaveTextContent("claude-haiku");
    expect(within(panel).getByTestId("panel-model")).not.toHaveTextContent("claude-sonnet");
    expect(within(panel).getByRole("link", { name: "CSV" }).getAttribute("href")).toContain("assistant=inst-concierge");
    fireEvent.click(within(panel).getByRole("button", { name: "By agent" }));
    expect(await within(panel).findByTestId("panel-agent")).toHaveTextContent("concierge-agent");
    expect(screen.getByRole("link", { name: "Its conversation turns on the Activity screen" })).toHaveAttribute(
      "href",
      "/activity?assistant=inst-concierge",
    );
  });

  it("says the spend cannot be narrowed when the answer carries no installation id, and reads no report", async () => {
    wrap(<InstallationDetail slug="invest" />);
    expect(await screen.findByTestId("tokens-and-cost-unavailable")).toHaveTextContent("cannot be narrowed yet");
    expect(screen.queryByTestId("tokens-and-cost")).not.toBeInTheDocument();
    expect(api.orgCosts).not.toHaveBeenCalled();
  });

  it("stops with the reason typed, posts it, and shows the turns cancelled and what was not stopped", async () => {
    const stopped = { at: "2026-11-12T09:30:00Z", by: "lea@northwind.dev", reason: "it quotes stale prices" };
    mocks.stop.mockImplementation(async () => {
      mocks.installation.mockResolvedValue(installed({ status: "suspended", stopped }));
      return {
        slug: "invest",
        status: "suspended",
        turns_cancelled: 2,
        not_stopped: [{ kind: "turn", id: "c-9", detail: "the replica did not answer" }],
      };
    });
    wrap(<InstallationDetail slug="invest" />);
    const card = await screen.findByTestId("assistant-stop");
    expect(within(card).queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Stop the assistant…" }));
    const confirmation = within(card).getByTestId("confirmation");
    const confirm = within(confirmation).getByRole("button", { name: "Stop the assistant" });
    // No reason, no stop.
    expect(confirm).toBeDisabled();
    expect(within(confirmation).getByRole("textbox")).toHaveAttribute("maxLength", "500");
    fireEvent.change(within(confirmation).getByRole("textbox"), { target: { value: "  it quotes stale prices " } });
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(mocks.stop).toHaveBeenCalledWith("northwind", "invest", "it quotes stale prices");
    const result = await screen.findByTestId("assistant-stop-result");
    expect(result).toHaveTextContent("Stopped. 2 conversation turns cancelled.");
    expect(result).toHaveTextContent("turn c-9: the replica did not answer");
    // The installation read again says who stopped it, when and why, and offers Resume.
    expect(await screen.findByTestId("assistant-stopped")).toHaveTextContent("Stopped by lea@northwind.dev on");
    expect(screen.getByTestId("assistant-stopped")).toHaveTextContent("it quotes stale prices");
    expect(screen.getByRole("button", { name: "Resume" })).toBeInTheDocument();
  });

  it("keeps the confirmation open with the server's message when a stop is refused", async () => {
    mocks.stop.mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "stopping an assistant needs assistant:manage" }));
    wrap(<InstallationDetail slug="invest" />);
    const card = await screen.findByTestId("assistant-stop");
    fireEvent.click(within(card).getByRole("button", { name: "Stop the assistant…" }));
    fireEvent.change(within(card).getByRole("textbox"), { target: { value: "wrong answers" } });
    await act(async () => {
      fireEvent.click(within(card).getByRole("button", { name: "Stop the assistant" }));
    });
    expect(await within(card).findByRole("alert")).toHaveTextContent("stopping an assistant needs assistant:manage");
    expect(within(card).getByTestId("confirmation")).toBeInTheDocument();
    expect(screen.queryByTestId("assistant-stop-result")).not.toBeInTheDocument();
  });

  it("offers Resume only while the assistant is stopped, and resuming clears the notice", async () => {
    const stopped = { at: "2026-11-12T09:30:00Z", by: "lea@northwind.dev", reason: "it quotes stale prices" };
    mocks.installation.mockResolvedValue(installed({ status: "suspended", stopped }));
    mocks.resume.mockImplementation(async () => {
      const ready = installed({ status: "ready", stopped: null });
      mocks.installation.mockResolvedValue(ready);
      return ready;
    });
    wrap(<InstallationDetail slug="invest" />);
    const notice = await screen.findByTestId("assistant-stopped");
    expect(notice).toHaveTextContent("Stopped by lea@northwind.dev on");
    expect(screen.queryByRole("button", { name: "Stop the assistant…" })).not.toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    });
    expect(mocks.resume).toHaveBeenCalledWith("northwind", "invest");
    await waitFor(() => expect(screen.queryByTestId("assistant-stopped")).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop the assistant…" })).toBeInTheDocument();
  });

  it("shows a refused resume", async () => {
    mocks.installation.mockResolvedValue(installed({ status: "suspended", stopped: { at: "2026-11-12T09:30:00Z", by: "lea", reason: "x" } }));
    mocks.resume.mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "the assistant is not stopped" }));
    wrap(<InstallationDetail slug="invest" />);
    await act(async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Resume" }));
    });
    expect(await screen.findByText("the assistant is not stopped")).toBeInTheDocument();
  });
});
