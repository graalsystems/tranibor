import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AgentPage from "@/app/agents/[slug]/page";
import { ApiError, api } from "@/lib/api";
import type { Agent, AgentSpec } from "@/lib/types";
import { toYaml } from "@/lib/yaml-dump";

/**
 * The Contents tab of an agent (S90-23): everything one version is made of, as text, read-only — its
 * instructions whole, its skills' files through the skill version API, what its code and MCP servers
 * run, its eval cases, and its spec as YAML.
 */
const query = vi.hoisted(() => ({ current: new URLSearchParams() }));
const nav = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => nav,
  usePathname: () => "/agents/architect",
  useSearchParams: () => query.current,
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
      agentMetrics: vi.fn().mockResolvedValue({ agent: "x", days: 30, runs: 0, succeeded: 0, failed: 0, cost_usd: 0 }),
      agentRuns: vi.fn().mockResolvedValue({ items: [] }),
      skill: vi.fn(),
      skillVersion: vi.fn(),
      orgConnector: vi.fn(),
      pluginProfiles: vi.fn(),
      agentImages: vi.fn().mockResolvedValue([{ name: "triager", digest_pinned: false }]),
      modelCatalogue: vi.fn().mockResolvedValue({ entries: [], tiers: {} }),
    },
  };
});

const INSTRUCTIONS = Array.from({ length: 20 }, (_, n) => `Instruction line ${n + 1} for {{ ticket.title }}`).join("\n");

const SPEC: AgentSpec = {
  instructions: INSTRUCTIONS,
  model: "profile:standard",
  language: "fr",
  skills: [
    { slug: "madr-4", version: 2 },
    { slug: "house-style" },
  ],
  mcp_servers: [
    { connector: "jira", tools: ["search_issues"] },
    { profile: "itsm/incidents@1", tools: ["get_incident"] },
  ],
  evals: [
    {
      name: "writes a title",
      input: { title: "Pick a queue", body: "We need a queue.\nKafka or SQS?" },
      must_contain: ["# Pick a queue"],
      must_not_contain: ["TODO"],
      expect_status: "done",
    },
  ],
};

const architect = (spec: AgentSpec = SPEC, over: Partial<Agent> = {}): Agent => ({
  slug: "architect",
  kind: "internal",
  display_name: "Architect",
  description: "Writes ADRs.",
  tags: [],
  status: "active",
  lifecycle: "active",
  latest_version: 2,
  scope: "org",
  can: { publish: true, manage: true, pin: true, fork_scopes: [] },
  versions: [
    { version: 2, spec, checksum: "sha256:2", pinned_by: [] },
    { version: 1, spec: { instructions: "The first instructions." }, checksum: "sha256:1", pinned_by: [] },
  ],
  ...over,
});

async function open(node: ReactNode) {
  document.body.innerHTML = "";
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback="…">{node}</Suspense>
      </QueryClientProvider>,
    );
  });
}
const page = () => <AgentPage params={Promise.resolve({ slug: "architect" })} />;

beforeEach(() => {
  vi.clearAllMocks();
  query.current = new URLSearchParams("tab=contents");
  vi.mocked(api.agent).mockResolvedValue(architect());
  vi.mocked(api.skill).mockImplementation(async (_org, slug) => ({ slug, status: "active", latest_version: 5 }));
  vi.mocked(api.skillVersion).mockImplementation(async (_org, slug, version) => ({
    version,
    digest: "sha256:abc",
    files: { "SKILL.md": `---\nname: ${slug}\n---\nThe body of ${slug} v${version}.`, "templates/adr.md": "# {title}" },
  }));
  vi.mocked(api.orgConnector).mockResolvedValue({
    name: "jira",
    kind: "tracker",
    type: "plugin-server",
    status: "ok",
    url: "http://jira-mcp.plugins.svc:8080/mcp",
    auth_mode: "platform",
    server: { plugin: "atlassian", version: "1.4.0", server: "jira", config_schema: {}, secret_fields: ["api_token"] },
    operations: [
      { name: "search_issues", access: "read", policy: "allowed" },
      { name: "create_issue", access: "write", policy: "approval" },
    ],
  });
  vi.mocked(api.pluginProfiles).mockResolvedValue({
    items: [
      {
        name: "incidents",
        plugin: "itsm",
        profile: "itsm/incidents@1",
        version: 1,
        description: "Read and file incidents.",
        tools: [{ name: "get_incident", access: "read" }],
        implementations: [{ plugin: "servicenow", server: "now", instances: [{ name: "now-prod", server: "now", default: true, state: "ready", status: "ok", last_error: null }] }],
      },
    ],
  });
});

describe("the Contents tab", () => {
  it("is a tab of the agent's page, after Definition, named in the address", async () => {
    query.current = new URLSearchParams();
    await open(page());
    const tabs = await screen.findByRole("navigation", { name: /Sections of Architect/ });
    const names = within(tabs).getAllByRole("link").map((l) => l.textContent);
    expect(names.slice(0, 3)).toEqual(["Overview", "Definition", "Contents"]);
    expect(within(tabs).getByRole("link", { name: "Contents" })).toHaveAttribute("href", "/agents/architect?tab=contents");
    expect(screen.queryByTestId("agent-contents")).toBeNull();
  });

  it("shows the whole instructions, never folded, with a copy button and the output language", async () => {
    await open(page());
    const text = await screen.findByTestId("contents-instructions-text");
    expect(text.textContent).toBe(INSTRUCTIONS);
    const card = screen.getByTestId("contents-instructions");
    expect(within(card).queryByRole("button", { name: /Show all|lines$/ })).toBeNull();
    expect(within(card).getByRole("button", { name: "Copy the instructions" })).toBeInTheDocument();
    expect(within(card).getByText("20 lines")).toBeInTheDocument();
    expect(screen.getByTestId("contents-language").textContent).toMatch(/French/);
  });

  it("shows a skill's files at the version the agent pins, through the skill version API", async () => {
    await open(page());
    const skill = await screen.findByTestId("contents-skill-madr-4");
    await waitFor(() => expect(within(skill).getByTestId("file-tree")).toBeInTheDocument());
    expect(api.skillVersion).toHaveBeenCalledWith("acme", "madr-4", 2);
    expect(within(skill).getByTestId("skill-version-note").textContent).toBe("v2, the version this agent pins");
    // The raw view shows SKILL.md as written; another file opens from the tree.
    expect(within(skill).getByLabelText("SKILL.md").textContent).toContain("The body of madr-4 v2.");
    fireEvent.click(within(skill).getByRole("button", { name: "adr.md" }));
    expect(within(skill).getByLabelText("templates/adr.md").textContent).toBe("# {title}");
  });

  it("shows an unpinned skill at its current version, and says so", async () => {
    await open(page());
    const skill = await screen.findByTestId("contents-skill-house-style");
    await waitFor(() => expect(api.skillVersion).toHaveBeenCalledWith("acme", "house-style", 5));
    expect(api.skill).toHaveBeenCalledWith("acme", "house-style");
    await waitFor(() =>
      expect(within(skill).getByTestId("skill-version-note").textContent).toBe(
        "v5, the skill's current version: this agent pins none",
      ),
    );
  });

  it("says a skill the reader cannot read is unreadable, and the rest of the tab still shows", async () => {
    vi.mocked(api.skillVersion).mockImplementation(async (_org, slug, version) => {
      if (slug === "madr-4") throw new ApiError(404, { title: "Not found" });
      return { version, digest: "sha256:abc", files: { "SKILL.md": "ok" } };
    });
    await open(page());
    const skill = await screen.findByTestId("contents-skill-madr-4");
    expect((await within(skill).findByTestId("skill-unreadable")).textContent).toBe("You cannot read this skill (HTTP 404).");
    expect(screen.getByTestId("contents-source-text")).toBeInTheDocument();
    expect(screen.getByTestId("contents-instructions-text")).toBeInTheDocument();
  });

  it("says what each MCP server runs and the tools it offers, by connector and by plugin profile", async () => {
    await open(page());
    const jira = await screen.findByTestId("contents-server-jira");
    await waitFor(() => expect(within(jira).getByTestId("connector-url").textContent).toBe("http://jira-mcp.plugins.svc:8080/mcp"));
    expect(within(jira).getByTestId("connector-plugin-server").textContent).toBe("the server jira of the plugin atlassian 1.4.0");
    expect(within(jira).getByTestId("connector-operations").textContent).toBe("search_issues (read), create_issue (write)");
    expect(jira.textContent).toContain("search_issues");
    const profile = screen.getByTestId("contents-profile-itsm/incidents@1");
    await waitFor(() => expect(within(profile).getByTestId("profile-implementations").textContent).toBe("servicenow/now (now-prod)"));
    expect(profile.textContent).toContain("Declared by the plugin itsm");
    expect(profile.textContent).toContain("get_incident (read)");
  });

  it("shows a code agent's image, command and whether its image is pinned by digest", async () => {
    vi.mocked(api.agent).mockResolvedValue(
      architect({ runtime: { kind: "code", image: "triager", command: ["python", "-m", "triager"] }, model: "profile:standard" }),
    );
    await open(page());
    const code = await screen.findByTestId("contents-code");
    const runtime = within(code).getByTestId("runtime-code");
    expect(runtime.textContent).toContain("Code · triager");
    expect(runtime.textContent).toContain("python -m triager");
    await waitFor(() => expect(within(code).getByTestId("image-pinned").textContent).toBe("not pinned by digest"));
  });

  it("shows each eval case's input and what the output must and must not hold", async () => {
    await open(page());
    const item = await screen.findByTestId("contents-eval");
    expect(item.textContent).toContain("writes a title");
    expect(item.textContent).toContain("title: Pick a queue");
    expect(item.textContent).toContain("We need a queue.");
    expect(item.textContent).toContain("# Pick a queue");
    expect(item.textContent).toContain("TODO");
    expect(item.textContent).toContain("done");
  });

  it("shows the whole spec as YAML, copyable, the instructions as a literal block", async () => {
    await open(page());
    const source = await screen.findByTestId("contents-source-text");
    expect(source.textContent).toBe(toYaml(SPEC));
    expect(source.textContent).toContain("instructions: |-\n  Instruction line 1 for {{ ticket.title }}\n");
    expect(source.textContent).toContain("    version: 2\n");
    expect(screen.getByRole("button", { name: "Copy the YAML" })).toBeInTheDocument();
  });

  it("reads the version ?version= names, and its picker moves between versions", async () => {
    query.current = new URLSearchParams("tab=contents&version=1");
    await open(page());
    expect((await screen.findByTestId("contents-instructions-text")).textContent).toBe("The first instructions.");
    expect(screen.getByTestId("contents-source-text").textContent).toBe("instructions: The first instructions.\n");
    fireEvent.change(screen.getByLabelText("Version"), { target: { value: "2" } });
    expect(nav.push).toHaveBeenCalledWith("/agents/architect?tab=contents");
  });

  it("shows a remote agent's card and its definition, and nothing a remote agent cannot have", async () => {
    const spec: AgentSpec = {
      runtime: {
        kind: "a2a",
        card_url: "https://a2a.example.com/.well-known/agent.json",
        credential: "rovo",
        pinned_card: { url: "https://a2a.example.com/a2a", digest: "sha256:card", protocol_version: "0.3" },
      } as AgentSpec["runtime"],
    };
    vi.mocked(api.agent).mockResolvedValue(architect(spec, { kind: "remote", latest_version: 1, versions: [{ version: 1, spec, checksum: "sha256:1", pinned_by: [] }] }));
    await open(page());
    expect(await screen.findByTestId("remote-definition")).toBeInTheDocument();
    expect(screen.getByTestId("contents-remote")).toBeInTheDocument();
    expect(screen.queryByTestId("contents-instructions")).toBeNull();
    expect(screen.queryByTestId("contents-skills")).toBeNull();
    const source = screen.getByTestId("contents-source-text").textContent!;
    expect(source).toContain("credential: rovo");
    expect(source).toContain("card_url: https://a2a.example.com/.well-known/agent.json");
  });
});
