import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import McpCataloguePage from "@/app/connectors/mcp-servers/page";
import { categoriesOf, matchesText, NO_FILTERS, stars, withToggle } from "@/lib/catalogue";
import { LOCALE_KEY, setLocale } from "@/lib/i18n";
import { loadCatalogue } from "@/lib/i18n/core";
import {
  authBrief,
  FEATURED_IDS,
  featuredOf,
  filterMcpEntries,
  inScope,
  OPERATOR_TOGGLE,
  showsFeatured,
  whyNot,
  whyNotInstallable,
} from "@/lib/mcp-catalogue";
import type { McpCatalogue, McpCatalogueEntry } from "@/lib/types";
import file from "../src/mocks/mcp-catalogue.json";

const { push, install, discover, enable, disable, overrides, orgConnector } = vi.hoisted(() => ({
  push: vi.fn(),
  orgConnector: vi.fn(),
  install: vi.fn(),
  discover: vi.fn(),
  enable: vi.fn(),
  disable: vi.fn(),
  // Per entry id: what the server decided for the caller (ADR 0074); the default is an administrator.
  overrides: new Map<string, Record<string, unknown>>(),
}));

vi.mock("next/navigation", () => ({ usePathname: () => "/connectors/mcp-servers", useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ push }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      mcpCatalogue: vi.fn(async () => withRights()),
      enableOrgConnector: enable,
      disableOrgConnector: disable,
      installMcpCatalogueEntry: install,
      discoverConnectorOperations: discover,
      orgConnectors: vi.fn(async () => ({ items: [], meta: { has_more: false, next_cursor: null } })),
      orgConnector,
    },
  };
});

/** The shipped file, as the API would answer an administrator: install where the entry allows it. */
function withRights(): McpCatalogue {
  const entries = (file.entries as unknown as McpCatalogueEntry[]).map((entry) => ({
    ...structuredClone(entry),
    can: { install: entry.install !== "needs_hosting", configure_projects: [], enable_projects: [] },
    cannot_reason: null,
    enablement: [],
    ...overrides.get(entry.id),
  }));
  return { ...structuredClone(file), entries } as unknown as McpCatalogue;
}

const catalogue = file as unknown as McpCatalogue;

beforeEach(() => {
  orgConnector.mockReset();
  orgConnector.mockResolvedValue({ name: "x", kind: "mcp", type: "mcp", status: "ok", operations: [] });
});

/** A card opens its detail drawer: the title is the button the whole card stretches. */
async function openDetail(id: string) {
  fireEvent.click(await screen.findByTestId(`open-${id}`));
  return screen.getByRole("dialog");
}

/** The local-process servers are hidden until the operator's checkbox is ticked. */
function showOperatorServers() {
  fireEvent.click(screen.getByLabelText("Include servers your operator hosts"));
}

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <McpCataloguePage />
    </QueryClientProvider>,
  );
}

describe("the MCP catalogue's pure parts", () => {
  it("every word must match, in any order", () => {
    expect(matchesText("GitHub source control", "control github")).toBe(true);
    expect(matchesText("GitHub source control", "gitlab")).toBe(false);
    expect(matchesText("anything", "")).toBe(true);
  });

  it("filters by text, category, official and installable", () => {
    const all = catalogue.entries;
    expect(all.length).toBeGreaterThanOrEqual(90);
    expect(filterMcpEntries(all, { ...NO_FILTERS, q: "github" }).map((e) => e.id)).toContain("github");
    const databases = filterMcpEntries(all, { ...NO_FILTERS, category: "databases" });
    expect(databases.length).toBeGreaterThan(3);
    expect(databases.every((e) => e.categories.includes("databases"))).toBe(true);
    const official = filterMcpEntries(all, withToggle(NO_FILTERS, "official", true));
    expect(official.length).toBeLessThan(all.length);
    expect(official.every((e) => e.official)).toBe(true);
    const installable = filterMcpEntries(all, withToggle(NO_FILTERS, "installable", true));
    expect(installable.length).toBeGreaterThan(10);
    expect(installable.every((e) => e.install === "installable")).toBe(true);
  });

  it("says why an entry cannot be installed, and nothing for one that can", () => {
    const byId = (id: string) => catalogue.entries.find((e) => e.id === id)!;
    // An OAuth entry installs for each person's own sign-in (ADR 0261), unless the deployment cannot carry it.
    expect(whyNotInstallable(byId("notion"))).toBeNull();
    expect(whyNotInstallable({ ...byId("notion"), install_routes: [] })).toMatch(/OAuth/);
    expect(whyNotInstallable(byId("playwright"))).toMatch(/local process/);
    expect(whyNotInstallable(byId("github"))).toBeNull();
  });

  it("writes stars and categories", () => {
    expect(stars(63088)).toBe("63 088");
    expect(categoriesOf(catalogue.entries)).toContain("developer-tools");
  });

  it("hides the local processes unless the operator's servers are asked for", () => {
    const all = catalogue.entries;
    const hosted = inScope(all, NO_FILTERS);
    expect(hosted.length).toBeLessThan(all.length);
    expect(hosted.every((e) => e.transport === "remote")).toBe(true);
    expect(filterMcpEntries(all, { ...NO_FILTERS, q: "playwright" })).toEqual([]);
    const withOperator = withToggle(NO_FILTERS, OPERATOR_TOGGLE, true);
    expect(filterMcpEntries(all, withOperator)).toHaveLength(all.length);
    expect(filterMcpEntries(all, { ...withOperator, q: "playwright" }).map((e) => e.id)).toEqual(["playwright"]);
  });

  it("features a fixed list, skips an id the library lacks or hosts locally, and only on an unfiltered library", () => {
    const featured = featuredOf(catalogue.entries).map((e) => e.id);
    expect(featured).toEqual([...FEATURED_IDS]);
    expect(featuredOf(catalogue.entries.filter((e) => e.id !== "linear")).map((e) => e.id)).not.toContain("linear");
    const local = catalogue.entries.map((e) => (e.id === "notion" ? { ...e, transport: "stdio" as const } : e));
    expect(featuredOf(local).map((e) => e.id)).not.toContain("notion");
    expect(showsFeatured(NO_FILTERS)).toBe(true);
    expect(showsFeatured(withToggle(NO_FILTERS, OPERATOR_TOGGLE, true))).toBe(true);
    expect(showsFeatured({ ...NO_FILTERS, q: "git" })).toBe(false);
    expect(showsFeatured({ ...NO_FILTERS, category: "databases" })).toBe(false);
    expect(showsFeatured(withToggle(NO_FILTERS, "official", true))).toBe(false);
  });

  it("says in two or three words how an entry signs in", () => {
    const byId = (id: string) => catalogue.entries.find((e) => e.id === id)!;
    expect(authBrief(byId("notion"))).toBe("Sign-in per person");
    expect(authBrief(byId("exa"))).toBe("No key");
    expect(authBrief(byId("github"))).toBe("API key");
  });

  it("explains a refusal with the server's sentence first, the entry's own limit second", () => {
    const byId = (id: string) => catalogue.entries.find((e) => e.id === id)!;
    const can = { install: true, configure_projects: [], enable_projects: [] };
    expect(whyNot({ ...byId("github"), can })).toBeNull();
    expect(whyNot({ ...byId("github"), can: { ...can, install: false }, cannot_reason: "ask the administrator" })).toBe(
      "ask the administrator",
    );
    expect(whyNot({ ...byId("playwright"), can })).toMatch(/local process/);
  });
});

describe("the catalogue page", () => {
  it("replaces the purpose box with one link to how MCP servers are governed", async () => {
    page();
    const link = await screen.findByRole("link", { name: /How MCP servers are governed/ });
    expect(link).toHaveAttribute("href", expect.stringMatching(/\/build\/tools$/));
    expect(link).toHaveAttribute("target", "_blank");
    expect(screen.queryByTestId("catalogue-purpose")).toBeNull();
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("says the library's version, and that it came from the signed feed when it did (ADR 0263)", async () => {
    const { api } = await import("@/lib/api");
    page();
    const bundled = await screen.findByTestId("catalogue-version");
    expect(bundled).toHaveTextContent(`Library ${catalogue.meta.catalogue_version}, generated`);
    expect(bundled).not.toHaveTextContent("signed feed");
    expect(bundled.textContent).toMatch(/\d{4}-\d{2}-\d{2}\.$/);
    expect(bundled).not.toHaveTextContent("Stars");
    cleanup();
    const fed = withRights();
    fed.meta = { ...fed.meta, catalogue_version: "2099.1.0", origin: "feed", fetched_at: "2099-01-02T03:04:05Z" };
    vi.mocked(api.mcpCatalogue).mockResolvedValueOnce(fed);
    page();
    const line = await screen.findByTestId("catalogue-version");
    expect(line).toHaveTextContent(/Library 2099\.1\.0, generated .*, from the project's signed feed, fetched 2099-01-02\./);
  });

  it("says it in French too, the feed and its date included (ADR 0241, ADR 0263)", async () => {
    const { api } = await import("@/lib/api");
    await loadCatalogue("fr");
    setLocale("fr");
    try {
      const fed = withRights();
      fed.meta = { ...fed.meta, catalogue_version: "2099.1.0", origin: "feed", fetched_at: "2099-01-02T03:04:05Z" };
      vi.mocked(api.mcpCatalogue).mockResolvedValueOnce(fed);
      page();
      const line = await screen.findByTestId("catalogue-version");
      expect(line).toHaveTextContent(
        /Bibliothèque 2099\.1\.0, générée le .*, issue du flux signé du projet, récupérée le 2099-01-02\./, // lang: fr-ok
      );
      cleanup();
      page();
      const bundled = await screen.findByTestId("catalogue-version");
      expect(bundled).toHaveTextContent(/^Bibliothèque .*\d{4}-\d{2}-\d{2}\.$/); // lang: fr-ok
      expect(bundled).not.toHaveTextContent("flux signé"); // lang: fr-ok
    } finally {
      act(() => setLocale("en"));
      window.localStorage.removeItem(LOCALE_KEY);
      document.cookie = `${LOCALE_KEY}=; path=/; max-age=0`;
      document.documentElement.lang = "en";
    }
  });

  it("lists compact cards: title, one line, how it signs in, one action; no stars", async () => {
    page();
    const github = await screen.findByTestId("entry-github");
    expect(github).toHaveTextContent("GitHub");
    expect(github).toHaveTextContent("API key");
    expect(github).not.toHaveTextContent(/stars/i);
    expect(github).not.toHaveTextContent("Bearer token");
    expect(within(github).getAllByRole("button").map((b) => b.textContent)).toEqual(["GitHub", "Install"]);
    expect(screen.getByTestId("entry-notion")).toHaveTextContent("Sign-in per person");
    expect(screen.getByTestId("entry-exa")).toHaveTextContent("No key");
    const hosted = catalogue.entries.filter((e) => e.transport === "remote").length;
    expect(screen.getByText(`${hosted} servers`)).toBeInTheDocument();
  });

  it("features a reviewed row first, once, then lists the other servers; a search hides the row", async () => {
    page();
    const row = await screen.findByTestId("featured-row");
    expect(within(row).getAllByRole("listitem")).toHaveLength(FEATURED_IDS.length);
    expect(within(row).getByTestId("entry-notion")).toBeInTheDocument();
    // Once: the grid below does not repeat what the row shows.
    expect(screen.getAllByTestId("entry-notion")).toHaveLength(1);
    expect(within(screen.getByTestId("catalogue-grid")).queryByTestId("entry-notion")).toBeNull();
    expect(within(screen.getByTestId("catalogue-grid")).getByTestId("entry-exa")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Featured", level: 2 })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search the library"), { target: { value: "notion" } });
    expect(screen.queryByTestId("featured-row")).toBeNull();
    expect(within(screen.getByTestId("catalogue-grid")).getByTestId("entry-notion")).toBeInTheDocument();
  });

  it("the facets narrow the library", async () => {
    page();
    await screen.findByTestId("entry-github");
    fireEvent.change(screen.getByLabelText("Search the library"), { target: { value: "grafana" } });
    expect(screen.getByTestId("entry-grafana")).toBeInTheDocument();
    expect(screen.queryByTestId("entry-github")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search the library"), { target: { value: "" } });

    fireEvent.click(screen.getByLabelText("Installable only"));
    expect(screen.queryByTestId("entry-notion")).toBeNull();
    expect(screen.getByTestId("entry-github")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search the library"), { target: { value: "no-such-server-anywhere" } });
    expect(screen.getByText("Nothing matches")).toBeInTheDocument();
  });

  it("hides the local processes until the operator's checkbox is ticked; then one is listed with its reason and a disabled install", async () => {
    page();
    await screen.findByTestId("entry-github");
    expect(screen.queryByTestId("entry-playwright")).toBeNull();
    const before = screen.getByRole("status").textContent;
    showOperatorServers();
    const playwright = screen.getByTestId("entry-playwright");
    expect(within(playwright).getByRole("button", { name: "Install" })).toBeDisabled();
    expect(screen.getByRole("status").textContent).not.toBe(before);
    const drawer = await openDetail("playwright");
    expect(drawer).toHaveTextContent("Runs as a local process");
    expect(drawer).toHaveTextContent("Local process");
    fireEvent.keyDown(document, { key: "Escape" });
    showOperatorServers();
    expect(screen.queryByTestId("entry-playwright")).toBeNull();
  });

  it("an OAuth entry installs per person, a hosted key one with its own token", async () => {
    page();
    const notion = await screen.findByTestId("entry-notion");
    expect(within(notion).getByRole("button", { name: "Install" })).toBeEnabled();
    expect(notion).toHaveTextContent("Sign-in per person");
    expect(within(screen.getByTestId("entry-github")).getByRole("button", { name: "Install" })).toBeEnabled();
  });

  it("a click on a card opens its detail drawer: publisher, licence, host, transport, auth, not installed", async () => {
    page();
    const drawer = await openDetail("github");
    expect(drawer).toHaveTextContent("About GitHub");
    const detail = within(drawer).getByTestId("mcp-detail");
    expect(within(detail).getByText("Official")).toBeInTheDocument();
    expect(detail).toHaveTextContent("Publisher");
    expect(detail).toHaveTextContent("Licence");
    expect(detail).toHaveTextContent("api.githubcopilot.com");
    expect(detail).toHaveTextContent("Hosted");
    expect(detail).toHaveTextContent("Bearer token");
    expect(detail).toHaveTextContent("Not installed in this organisation.");
    expect(detail).not.toHaveTextContent(/stars/i);
    // Install is in the drawer too, and opens the install form in place of it.
    fireEvent.click(within(drawer).getByRole("button", { name: "Install" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Install GitHub");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("the drawer says when the recorder last saw a hosted server answer, and says nothing when it never did", async () => {
    const probed = (file.entries as unknown as McpCatalogueEntry[]).find((e) => e.probed_at);
    expect(probed?.probed_at).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    const id = probed?.id ?? "";
    const { api } = await import("@/lib/api");
    page();
    const drawer = await openDetail(id);
    expect(within(drawer).getByTestId("mcp-probed-at")).toHaveTextContent(`Probed on ${probed?.probed_at}`);
    cleanup();
    // Never probed (the shipped file has no date for it): no line, not an empty one.
    const never = withRights();
    never.entries = never.entries.map((e) => (e.id === id ? { ...e, probed_at: null } : e));
    vi.mocked(api.mcpCatalogue).mockResolvedValueOnce(never);
    page();
    const bare = await openDetail(id);
    expect(within(bare).queryByTestId("mcp-probed-at")).toBeNull();
    expect(bare).not.toHaveTextContent(/probed/i);
  });

  it("says it in French too (ADR 0241)", async () => {
    const probed = (file.entries as unknown as McpCatalogueEntry[]).find((e) => e.probed_at);
    await loadCatalogue("fr");
    setLocale("fr");
    try {
      page();
      const drawer = await openDetail(probed?.id ?? "");
      expect(within(drawer).getByTestId("mcp-probed-at")).toHaveTextContent(`Sondé le ${probed?.probed_at}`); // lang: fr-ok
    } finally {
      act(() => setLocale("en"));
      window.localStorage.removeItem(LOCALE_KEY);
      document.cookie = `${LOCALE_KEY}=; path=/; max-age=0`;
      document.documentElement.lang = "en";
    }
  });

  it("an installed entry's drawer reads its connector and shows its tools with read or write", async () => {
    orgConnector.mockResolvedValue({
      name: "github",
      kind: "mcp",
      type: "mcp",
      status: "ok",
      operations: [
        { name: "search_code", access: "read", policy: "forbidden" },
        { name: "create_issue", access: "write", policy: "approval" },
      ],
    });
    overrides.set("github", {
      state: "installed",
      installed_as: ["github"],
      can: { install: true, configure_projects: [], enable_projects: [] },
      enablement: [{ connector: "github", availability: "selected_projects", enabled_projects: [] }],
    });
    page();
    const drawer = await openDetail("github");
    expect(orgConnector).toHaveBeenCalledWith("acme", "github");
    const tools = await within(drawer).findByTestId("tools-github");
    // An administrator gets the connector's own tools panel (#2650): a control per tool.
    expect(await within(tools).findByText("search_code")).toBeInTheDocument();
    expect(tools).toHaveTextContent("create_issue");
    expect(tools).toHaveTextContent("write");
    expect(tools).toHaveTextContent("read");
    expect(within(tools).getAllByRole("radiogroup").length).toBeGreaterThan(0);
    overrides.clear();
  });

  it("a member sees the tools as a list, and a connector that cannot be read says so", async () => {
    orgConnector.mockResolvedValue({
      name: "github",
      kind: "mcp",
      type: "mcp",
      status: "ok",
      operations: [{ name: "search_code", access: "read", policy: "forbidden" }],
    });
    overrides.set("github", {
      state: "installed",
      installed_as: ["github"],
      can: { install: false, configure_projects: [], enable_projects: [] },
      cannot_reason: "connectors of acme are installed by its administrator",
      enablement: [{ connector: "github", availability: "selected_projects", enabled_projects: [] }],
    });
    page();
    let drawer = await openDetail("github");
    const tools = await within(drawer).findByTestId("tools-github");
    expect(await within(tools).findByText("search_code")).toBeInTheDocument();
    expect(within(tools).queryAllByRole("radiogroup")).toHaveLength(0);
    expect(tools).toHaveTextContent("Only an administrator opens or closes a tool.");
    fireEvent.keyDown(document, { key: "Escape" });
    orgConnector.mockRejectedValue(new Error("not allowed"));
    drawer = await openDetail("github");
    expect(await within(drawer).findByText(/could not be read: not allowed/)).toBeInTheDocument();
    overrides.clear();
  });

  it("a card says how many tools an installed server has, when its connector says", async () => {
    const { api } = await import("@/lib/api");
    vi.mocked(api.orgConnectors).mockResolvedValue({
      items: [{ name: "github", kind: "mcp", type: "mcp", status: "ok", operation_count: 41 }],
      meta: { has_more: false, next_cursor: null },
    } as never);
    overrides.set("github", { state: "installed", installed_as: ["github"] });
    page();
    const github = await screen.findByTestId("entry-github");
    await waitFor(() => expect(github).toHaveTextContent("Tools: 41"));
    expect(within(github).getByRole("button", { name: "Installed" })).toBeInTheDocument();
    expect(within(github).queryByRole("button", { name: "Install" })).toBeNull();
    expect(within(screen.getByTestId("entry-exa")).queryByText(/Tools:/)).toBeNull();
    overrides.clear();
  });

  it("the drawer seals a typed token by default, then discovers and lands on the connector (S39-06e)", async () => {
    install.mockResolvedValue({ name: "gh", kind: "mcp", type: "mcp", operations: [] });
    discover.mockResolvedValue({ added: ["search"], changed: [], removed: [], unchanged: 0 });
    page();
    fireEvent.click(within(await screen.findByTestId("entry-github")).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    expect(drawer).toHaveTextContent("Install GitHub");
    const submit = within(drawer).getByRole("button", { name: "Install" });
    expect(submit).toBeDisabled();

    fireEvent.change(within(drawer).getByLabelText("Connector name"), { target: { value: "" } });
    fireEvent.change(within(drawer).getByLabelText("Connector name"), { target: { value: "gh" } });
    // The organisation's own token, typed once: a password field, sealed by the platform, no operator.
    const token = within(drawer).getByLabelText("token value");
    expect(token).toHaveAttribute("type", "password");
    fireEvent.change(token, { target: { value: "ghp_typed_once" } });
    fireEvent.click(submit);

    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(install).toHaveBeenCalledWith("acme", "github", {
      name: "gh",
      secret_refs: {},
      secret_values: { token: "ghp_typed_once" },
      availability: "selected_projects",
    });
    expect(discover).toHaveBeenCalledWith("acme", "gh");
    expect(push.mock.calls[0]![0]).toMatch(/^\/connectors\/installed\/gh\?discovery=/);
  });

  it("an entry with no credential posts none, and a refusal stays in the drawer", async () => {
    install.mockReset();
    install.mockRejectedValue(new Error("a connector `exa` already exists in acme"));
    page();
    fireEvent.click(within(await screen.findByTestId("entry-exa")).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    expect(within(drawer).queryByLabelText("token value")).toBeNull();
    expect(drawer).toHaveTextContent("takes no credential");
    fireEvent.click(within(drawer).getByRole("button", { name: "Install" }));
    expect(await within(drawer).findByText(/already exists/)).toBeInTheDocument();
    expect(install).toHaveBeenCalledWith("acme", "exa", { name: "exa", secret_refs: {}, availability: "selected_projects" });
    expect(push).not.toHaveBeenCalledWith(expect.stringContaining("/exa"));
  });

  it("Escape closes the drawer, the detail one as well", async () => {
    page();
    fireEvent.click(within(await screen.findByTestId("entry-github")).getByRole("button", { name: "Install" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    await openDetail("github");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("rights and per-project enablement (ADR 0074)", () => {
  it("an entry the caller cannot install has a disabled button and the server's reason", async () => {
    overrides.set("github", { can: { install: false, configure_projects: [], enable_projects: [] }, cannot_reason: "connectors of acme are installed by its administrator" });
    page();
    const github = await screen.findByTestId("entry-github");
    expect(within(github).getByRole("button", { name: "Install" })).toBeDisabled();
    const drawer = await openDetail("github");
    expect(within(drawer).getByRole("button", { name: "Install" })).toBeDisabled();
    expect(drawer).toHaveTextContent("installed by its administrator");
    overrides.clear();
  });

  it("the install form offers selected projects by default and posts every project when chosen", async () => {
    install.mockReset();
    install.mockResolvedValue({ name: "github", kind: "mcp", type: "mcp", operations: [] });
    discover.mockResolvedValue({ added: [], changed: [], removed: [], unchanged: 0 });
    page();
    fireEvent.click(within(await screen.findByTestId("entry-github")).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    expect(within(drawer).getByLabelText(/Selected projects/)).toBeChecked();
    fireEvent.click(within(drawer).getByLabelText("Every project"));
    fireEvent.change(within(drawer).getByLabelText("token value"), { target: { value: "ghp_typed_once" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Install" }));
    await waitFor(() => expect(install).toHaveBeenCalled());
    expect(install.mock.calls[0]![2]).toMatchObject({ availability: "all_projects" });
  });

  it("a reference stays possible for an operator's vault, and a value typed as one is refused", async () => {
    install.mockReset();
    install.mockResolvedValue({ name: "github", kind: "mcp", type: "mcp", operations: [] });
    discover.mockResolvedValue({ added: [], changed: [], removed: [], unchanged: 0 });
    page();
    fireEvent.click(within(await screen.findByTestId("entry-github")).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    const submit = within(drawer).getByRole("button", { name: "Install" });
    fireEvent.click(within(drawer).getByRole("button", { name: "Use a reference instead" }));
    fireEvent.change(within(drawer).getByLabelText("token reference"), { target: { value: "ghp_not_a_reference" } });
    expect(within(drawer).getByRole("alert")).toHaveTextContent("A reference is expected");
    expect(submit).toBeDisabled();
    fireEvent.change(within(drawer).getByLabelText("token reference"), { target: { value: "env:CONNECTOR_GITHUB" } });
    fireEvent.click(submit);
    await waitFor(() => expect(install).toHaveBeenCalled());
    expect(install.mock.calls[0]![2]).toEqual({
      name: "github",
      secret_refs: { token: "env:CONNECTOR_GITHUB" },
      availability: "selected_projects",
    });
  });

  it("an installed entry says where it is on, and Projects… toggles a project through the API", async () => {
    enable.mockResolvedValue({});
    overrides.set("github", {
      state: "installed",
      installed_as: ["github"],
      can: { install: true, configure_projects: [], enable_projects: ["billing-api", "checkout-web"] },
      enablement: [{ connector: "github", availability: "selected_projects", enabled_projects: [] }],
    });
    page();
    const detail = await openDetail("github");
    expect(detail).toHaveTextContent("on in no project yet");
    fireEvent.click(within(detail).getByRole("button", { name: "Projects…" }));
    const drawer = screen.getByRole("dialog");
    fireEvent.click(within(drawer).getByLabelText("billing-api"));
    await waitFor(() => expect(enable).toHaveBeenCalledWith("billing-api", "github"));
    fireEvent.click(within(drawer).getByLabelText("billing-api"));
    await waitFor(() => expect(disable).toHaveBeenCalledWith("billing-api", "github"));
    overrides.clear();
  });

  it("a refusal stays in the drawer, and an entry with no project to enable has no Projects…", async () => {
    enable.mockRejectedValue(new Error("only the owner of billing-api may"));
    overrides.set("github", {
      state: "installed",
      can: { install: true, configure_projects: [], enable_projects: ["billing-api"] },
      enablement: [{ connector: "github", availability: "selected_projects", enabled_projects: [] }],
    });
    overrides.set("exa", {
      state: "installed",
      enablement: [{ connector: "exa", availability: "selected_projects", enabled_projects: [] }],
    });
    page();
    expect(within(await openDetail("exa")).queryByRole("button", { name: "Projects…" })).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(await openDetail("github")).getByRole("button", { name: "Projects…" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByLabelText("billing-api"));
    expect(await within(screen.getByRole("dialog")).findByText(/only the owner/)).toBeInTheDocument();
    overrides.clear();
  });

  it("an entry on in many projects names three at most, and its panel sorts, counts and filters them", async () => {
    const many = Array.from({ length: 9 }, (_, i) => `p-${i + 1}`).reverse();
    overrides.set("github", {
      state: "installed",
      installed_as: ["github"],
      can: { install: true, configure_projects: [], enable_projects: many },
      enablement: [{ connector: "github", availability: "selected_projects", enabled_projects: ["p-1", "p-2", "p-3", "p-4"] }],
    });
    page();
    const detail = await openDetail("github");
    expect(within(detail).getByTestId("enablement-github")).toHaveTextContent("on in p-1, p-2 and 2 more");
    fireEvent.click(within(detail).getByRole("button", { name: "Projects…" }));
    const drawer = screen.getByRole("dialog");
    expect(within(drawer).getByTestId("enablement-count")).toHaveTextContent("On in 4 of the 9 projects you can switch.");
    expect(within(drawer).getAllByRole("checkbox").map((box) => box.closest("label")?.textContent)).toEqual(
      ["p-1", "p-2", "p-3", "p-4", "p-5", "p-6", "p-7", "p-8", "p-9"],
    );
    fireEvent.change(within(drawer).getByLabelText("Filter projects"), { target: { value: "p-7" } });
    expect(within(drawer).getAllByRole("checkbox")).toHaveLength(1);
    overrides.clear();
  });

  it("two installations of one entry name their own Projects… button", async () => {
    overrides.set("github", {
      state: "installed",
      installed_as: ["github", "github-eu"],
      can: { install: true, configure_projects: [], enable_projects: ["billing-api"] },
      enablement: [
        { connector: "github", availability: "selected_projects", enabled_projects: [] },
        { connector: "github-eu", availability: "selected_projects", enabled_projects: [] },
      ],
    });
    page();
    const github = await openDetail("github");
    expect(within(github).getByRole("button", { name: "Projects of github…" })).toBeInTheDocument();
    expect(within(github).getByRole("button", { name: "Projects of github-eu…" })).toBeInTheDocument();
    expect(within(github).queryByRole("button", { name: "Projects…" })).toBeNull();
    overrides.clear();
  });

  it("an entry on for every project says so", async () => {
    overrides.set("github", { state: "installed", enablement: [{ connector: "github", availability: "all_projects", enabled_projects: [] }] });
    page();
    expect(within(await openDetail("github")).getByTestId("enablement-github")).toHaveTextContent("on for every project");
    overrides.clear();
  });
});


describe("the vendor's logo", () => {
  it("is on the card, in the featured row and in the detail drawer (initials when there is none)", async () => {
    page();
    const card = await screen.findByTestId("entry-notion");
    expect(within(card).getByTestId("vendor-initials")).toHaveTextContent("NO");
    const featured = screen.getByTestId("featured-row");
    expect(within(featured).getByTestId("entry-notion").querySelector('[data-testid^="vendor-"]')).not.toBeNull();
    const drawer = await openDetail("notion");
    expect(within(drawer).getByTestId("vendor-initials")).toBeInTheDocument();
  });
});
