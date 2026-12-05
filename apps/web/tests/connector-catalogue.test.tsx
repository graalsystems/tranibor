import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ConnectorCataloguePage from "@/app/connectors/types/page";
import { NO_FILTERS, withToggle } from "@/lib/catalogue";
import { filterConnectorEntries, projectRows } from "@/lib/connector-catalogue";
import { someOf } from "@/lib/format";
import type { ConnectorCatalogue, ConnectorCatalogueEntry } from "@/lib/types";
import { connectorCatalogue } from "@/mocks/data";

const { state, nav } = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const nav = {
    search: "",
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    set(search: string) {
      nav.search = search;
      listeners.forEach((listener) => listener());
    },
  };
  return { state: { catalogue: null as unknown }, nav };
});

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    usePathname: () => "/connectors/types",
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(nav.subscribe, () => nav.search)),
    useRouter: () => ({ replace: (url: string) => nav.set(url.split("?")[1] ?? "") }),
  };
});
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, connectorCatalogue: vi.fn(async () => structuredClone(state.catalogue) as ConnectorCatalogue) },
  };
});

const entry = (kind: string, type: string, display: string, family: string, scope: "organisation" | "project", extra: Partial<ConnectorCatalogueEntry> = {}): ConnectorCatalogueEntry => ({
  kind,
  type,
  display,
  family,
  scope,
  capabilities: [kind],
  secret_fields: [],
  operations: 0,
  installed_as: [],
  configured_in: [],
  enablement: [],
  can: { install: false, configure_projects: [], enable_projects: [] },
  cannot_reason: null,
  ...extra,
});

const ADMIN: ConnectorCatalogue = {
  entries: [
    entry("scm", "github", "GitHub", "Source code", "project", {
      configured_in: ["billing-api"],
      can: { install: false, configure_projects: ["billing-api"], enable_projects: [] },
    }),
    entry("tracker", "jira", "Jira Cloud", "Work trackers", "project", { secret_fields: ["api_token", "webhook_secret"] }),
    entry("identity", "entra", "Microsoft Entra ID", "Directory", "organisation", {
      operations: 6,
      secret_fields: ["client_secret"],
      installed_as: ["entra-acme"],
      enablement: [{ connector: "entra-acme", availability: "selected_projects", enabled_projects: [] }],
      can: { install: true, configure_projects: [], enable_projects: ["billing-api"] },
    }),
  ],
};

function page(catalogue: ConnectorCatalogue, search = "") {
  state.catalogue = catalogue;
  nav.search = search;
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConnectorCataloguePage />
    </QueryClientProvider>,
  );
}

describe("the connector catalogue page (ADR 0074)", () => {
  it("says what it is for: the platform's own API integrations, under the connector's account, not the agents' tools", async () => {
    page(ADMIN);
    const purpose = await screen.findByRole("complementary", { name: /the platform's own integrations/ });
    expect(purpose).toHaveTextContent("Tranibor calls these systems through their APIs");
    expect(purpose).toHaveTextContent("never under the person who started the workflow");
    expect(within(purpose).getByRole("link", { name: /MCP servers/ })).toHaveAttribute("href", "/connectors/mcp-servers");
  });

  it("groups the cards by family, in the server's order, each with its icon and a scope badge", async () => {
    page(ADMIN);
    await screen.findByTestId("entry-scm-github");
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Source code", "Work trackers", "Directory"]);
    const github = screen.getByTestId("entry-scm-github");
    expect(github.querySelector('[data-icon="brand:github"]')).not.toBeNull();
    expect(within(github).getByText("Project")).toBeInTheDocument();
    expect(github).toHaveTextContent("scm/github");
    expect(github).toHaveTextContent("Configured in billing-api");
    const entra = screen.getByTestId("entry-identity-entra");
    expect(within(entra).getByText("Organisation")).toBeInTheDocument();
    expect(entra).toHaveTextContent("6 operations");
    expect(entra).toHaveTextContent("Needs 1 secret");
    expect(screen.getByTestId("entry-tracker-jira")).toHaveTextContent("Needs 2 secrets");
    expect(entra).toHaveTextContent("on in no project yet");
  });

  it("an administrator declares an organisation connector from a link that preselects its type", async () => {
    page(ADMIN);
    const entra = await screen.findByTestId("entry-identity-entra");
    expect(within(entra).getByRole("link", { name: "Declare" })).toHaveAttribute("href", "/connectors/installed/new?type=identity/entra");
    expect(within(entra).getByRole("button", { name: "Projects…" })).toBeInTheDocument();
  });

  it("a project owner configures in their project and is told why for the rest", async () => {
    const owner: ConnectorCatalogue = {
      entries: [
        ADMIN.entries[0]!,
        entry("identity", "entra", "Microsoft Entra ID", "Directory", "organisation", {
          cannot_reason: "connectors of acme are installed by its administrator",
        }),
        entry("tracker", "jira", "Jira Cloud", "Work trackers", "project", {
          cannot_reason: "only the owner of a project or an administrator configures its connectors",
        }),
      ],
    };
    page(owner);
    const github = await screen.findByTestId("entry-scm-github");
    expect(within(github).getByRole("link", { name: /Configure in\s+billing-api/ })).toHaveAttribute(
      "href",
      "/p/billing-api/settings/connections#connections",
    );
    const entra = screen.getByTestId("entry-identity-entra");
    expect(within(entra).queryByRole("link", { name: "Declare" })).toBeNull();
    expect(entra).toHaveTextContent("installed by its administrator");
    expect(screen.getByTestId("entry-tracker-jira")).toHaveTextContent("configures its connectors");
  });

  it("the family facet narrows the grid, and the scope toggle keeps one scope", async () => {
    page(ADMIN);
    await screen.findByTestId("entry-scm-github");
    fireEvent.change(screen.getByLabelText("Category"), { target: { value: "Directory" } });
    expect(screen.queryByTestId("entry-scm-github")).toBeNull();
    expect(screen.getByTestId("entry-identity-entra")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Category"), { target: { value: "" } });
    fireEvent.click(screen.getByLabelText("Project connectors"));
    expect(screen.queryByTestId("entry-identity-entra")).toBeNull();
    expect(screen.getByTestId("entry-scm-github")).toBeInTheDocument();
  });

  it("Projects… opens the enablement drawer of the connector", async () => {
    page(ADMIN);
    fireEvent.click(within(await screen.findByTestId("entry-identity-entra")).getByRole("button", { name: "Projects…" }));
    const drawer = screen.getByRole("dialog");
    expect(drawer).toHaveTextContent("Projects for entra-acme");
    expect(within(drawer).getByLabelText("billing-api")).not.toBeChecked();
  });
});

describe("filterConnectorEntries", () => {
  it("searches display, kind, type and family; both scope toggles on means every scope", () => {
    const all = ADMIN.entries;
    expect(filterConnectorEntries(all, { ...NO_FILTERS, q: "entra" }).map((e) => e.type)).toEqual(["entra"]);
    expect(filterConnectorEntries(all, { ...NO_FILTERS, q: "work trackers" }).map((e) => e.type)).toEqual(["jira"]);
    const both = withToggle(withToggle(NO_FILTERS, "organisation", true), "project", true);
    expect(filterConnectorEntries(all, both)).toHaveLength(3);
    expect(filterConnectorEntries(all, withToggle(NO_FILTERS, "organisation", true)).map((e) => e.type)).toEqual(["entra"]);
  });
});

const PROJECTS = Array.from({ length: 12 }, (_, i) => `p-${String(i + 1).padStart(2, "0")}`);

/** An administrator of an organisation of twelve projects: GitHub is configured in nine of them. */
const MANY: ConnectorCatalogue = {
  entries: [
    entry("scm", "github", "GitHub", "Source code", "project", {
      configured_in: PROJECTS.slice(0, 9),
      can: { install: false, configure_projects: PROJECTS, enable_projects: [] },
    }),
    entry("identity", "entra", "Microsoft Entra ID", "Directory", "organisation", {
      installed_as: ["entra-acme"],
      enablement: [{ connector: "entra-acme", availability: "selected_projects", enabled_projects: PROJECTS.slice(0, 5) }],
      can: { install: true, configure_projects: [], enable_projects: PROJECTS },
    }),
  ],
};

/** The links and buttons of a card's or a row's actions. */
function controls(scope: HTMLElement): HTMLElement[] {
  return [...within(scope).queryAllByRole("link"), ...within(scope).queryAllByRole("button")];
}

describe("a card does not grow with the organisation's projects", () => {
  it("one Configure… button for twelve projects, and a few names then how many more", async () => {
    page(MANY);
    const github = await screen.findByTestId("entry-scm-github");
    expect(controls(screen.getByTestId("actions-scm-github")).map((c) => c.textContent)).toEqual(["Configure…"]);
    expect(within(github).queryByRole("link", { name: /Configure in/ })).toBeNull();
    expect(github).toHaveTextContent("Configured in p-01, p-02 and 7 more");
    expect(github).not.toHaveTextContent("p-09");
    expect(screen.getByTestId("enablement-entra-acme")).toHaveTextContent("on in p-01, p-02 and 3 more");
  });

  it("the description is said once for the page, not on every card", async () => {
    page(MANY);
    const github = await screen.findByTestId("entry-scm-github");
    expect(github).not.toHaveTextContent("Configured in a project's settings");
    expect(within(github).getByText("Project")).toHaveAttribute("title", "Configured in a project's settings, by its owner.");
  });

  it("Configure… opens the type's projects, configured first, filterable, each linking to its settings", async () => {
    page(MANY);
    fireEvent.click(within(await screen.findByTestId("entry-scm-github")).getByRole("button", { name: "Configure…" }));
    const drawer = screen.getByRole("dialog");
    expect(drawer).toHaveTextContent("Projects for GitHub");
    expect(within(drawer).getByTestId("projects-configured")).toHaveTextContent("Configured (9)");
    expect(within(drawer).getByTestId("projects-not-configured")).toHaveTextContent("Not configured (3)");
    expect(within(drawer).getByRole("link", { name: "Configure in p-12" })).toHaveAttribute(
      "href",
      "/p/p-12/settings/connections#connections",
    );
    expect(within(drawer).getByRole("link", { name: "Settings of p-01" })).toBeInTheDocument();
    fireEvent.change(within(drawer).getByLabelText("Filter projects"), { target: { value: "p-1" } });
    expect(within(drawer).getByTestId("projects-configured")).toHaveTextContent("Configured (0)");
    expect(within(drawer).getByTestId("projects-not-configured")).toHaveTextContent("Not configured (3)");
  });

  it("a few projects need no filter", async () => {
    page({
      entries: [
        entry("scm", "github", "GitHub", "Source code", "project", {
          can: { install: false, configure_projects: ["a", "b"], enable_projects: [] },
        }),
      ],
    });
    fireEvent.click(within(await screen.findByTestId("entry-scm-github")).getByRole("button", { name: "Configure…" }));
    expect(within(screen.getByRole("dialog")).queryByLabelText("Filter projects")).toBeNull();
  });
});

describe("opened for a project (?project=)", () => {
  it("offers that project in one click, the others in the panel, and says so", async () => {
    page(MANY, "project=p-03");
    await screen.findByTestId("entry-scm-github");
    const actions = screen.getByTestId("actions-scm-github");
    expect(controls(actions).map((c) => c.textContent?.replace(/\s+/g, " ").trim())).toEqual(["Configure in p-03", "Other projects…"]);
    expect(within(actions).getByRole("link")).toHaveAttribute("href", "/p/p-03/settings/connections#connections");
    expect(screen.getByTestId("project-context")).toHaveTextContent("Configuring for p-03");
    fireEvent.click(screen.getByRole("button", { name: "Show every project" }));
    expect(screen.queryByTestId("project-context")).toBeNull();
    expect(controls(screen.getByTestId("actions-scm-github")).map((c) => c.textContent)).toEqual(["Configure…"]);
  });

  it("a project the caller cannot configure in gets no shortcut", async () => {
    page(MANY, "project=elsewhere");
    await screen.findByTestId("entry-scm-github");
    expect(within(screen.getByTestId("actions-scm-github")).queryByRole("link")).toBeNull();
  });
});

describe("the list view (?view=list)", () => {
  it("one row per type with the same actions, and back to cards", async () => {
    page(MANY);
    await screen.findByTestId("entry-scm-github");
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    expect(nav.search).toBe("view=list");
    expect(screen.queryByTestId("entry-scm-github")).toBeNull();
    const row = screen.getByTestId("row-scm-github");
    expect(row).toHaveTextContent("GitHub");
    expect(row).toHaveTextContent("Configured in p-01, p-02 and 7 more");
    expect(within(row).getByRole("button", { name: "Configure…" })).toBeInTheDocument();
    expect(within(screen.getByTestId("row-identity-entra")).getByRole("link", { name: "Declare" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Cards" }));
    expect(nav.search).toBe("");
    expect(screen.getByTestId("entry-scm-github")).toBeInTheDocument();
  });

  it("opens on the list when the address says so, and keeps the project", async () => {
    page(MANY, "view=list&project=p-03");
    const row = await screen.findByTestId("row-scm-github");
    expect(within(row).getByRole("link", { name: /Configure in\s+p-03/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cards" }));
    expect(nav.search).toBe("project=p-03");
  });
});

describe("someOf and projectRows", () => {
  it("names up to three, then two and how many more", () => {
    expect(someOf([])).toBe("");
    expect(someOf(["a", "b", "c"])).toBe("a, b, c");
    expect(someOf(["a", "b", "c", "d"])).toBe("a, b and 2 more");
  });

  it("splits configured from configurable, sorted, a configured project the caller cannot touch without a link", () => {
    const github = entry("scm", "github", "GitHub", "Source code", "project", {
      configured_in: ["zeta", "alpha"],
      can: { install: false, configure_projects: ["beta", "alpha"], enable_projects: [] },
    });
    expect(projectRows(github)).toEqual({
      configured: [
        { slug: "alpha", canConfigure: true },
        { slug: "zeta", canConfigure: false },
      ],
      notConfigured: [{ slug: "beta", canConfigure: true }],
    });
    expect(projectRows(github, "ET").notConfigured.map((r) => r.slug)).toEqual(["beta"]);
  });
});

describe("an organisation type installed twice", () => {
  it("names the installation on each Projects… button", async () => {
    page({
      entries: [
        entry("identity", "entra", "Microsoft Entra ID", "Directory", "organisation", {
          installed_as: ["entra-eu", "entra-us"],
          enablement: [
            { connector: "entra-eu", availability: "selected_projects", enabled_projects: [] },
            { connector: "entra-us", availability: "selected_projects", enabled_projects: [] },
          ],
          can: { install: true, configure_projects: [], enable_projects: ["billing-api"] },
        }),
      ],
    });
    const entra = await screen.findByTestId("entry-identity-entra");
    expect(within(entra).getByRole("button", { name: "Projects of entra-eu…" })).toBeInTheDocument();
    expect(within(entra).getByRole("button", { name: "Projects of entra-us…" })).toBeInTheDocument();
  });
});

describe("the demo's connector catalogue", () => {
  it("lists each type once, as the API does", () => {
    const keys = connectorCatalogue().entries.map((e) => `${e.kind}/${e.type}`);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
