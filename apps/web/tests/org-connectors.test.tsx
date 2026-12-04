import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import NewConnectorPage from "@/app/connectors/installed/new/page";
import OrgConnectorsPage from "@/app/connectors/installed/page";
import { InstalledConnectorView } from "@/components/connectors/installed-connector";
import { deliveryRows, groupConnectors } from "@/components/org-connectors";
import { ApiError, api } from "@/lib/api";
import { kindLabel } from "@/lib/connector-kinds";
import { legacyTarget } from "@/lib/installed-connectors";
import type { ConnectorDto, ConnectorType, OrgConnector } from "@/lib/types";

const { params } = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const { annuaire, parc, fournisseur, outil, type } = vi.hoisted(() => ({
  annuaire: { name: "entra-acme", kind: "identity", type: "entra", operations: [] } as unknown as OrgConnector,
  parc: { name: "parc", kind: "mdm", type: "demo", operations: [] } as unknown as OrgConnector,
  fournisseur: { name: "supplier-agent", kind: "mcp", type: "mcp", operations: [] } as unknown as OrgConnector,
  outil: (kind: string, type: string, status = "ok") => ({ kind, type, status, config: {} }) as ConnectorDto,
  type: (kind: string, name: string) =>
    ({ kind, type: name, display: name, config_schema: {}, secret_fields: [] }) as unknown as ConnectorType,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...reel,
    api: {
      ...reel.api,
      orgConnectors: vi.fn().mockResolvedValue({ items: [annuaire, fournisseur, parc], meta: { has_more: false, next_cursor: null } }),
      orgConnector: vi.fn(async (_org: string, name: string) => [annuaire, fournisseur, parc].find((c) => c.name === name)),
      projects: vi.fn().mockResolvedValue({
        items: [
          { slug: "billing-api", name: "Billing API" },
          { slug: "rh", name: "HR" },
        ],
        meta: { has_more: false },
      }),
      connectors: vi.fn(async (slug: string) => {
        if (slug === "rh") throw new reel.ApiError(403, { title: "Forbidden" });
        return [outil("cd", "argocd", "error"), outil("tracker", "jira"), outil("notify", "slack")];
      }),
      connectorTypes: vi.fn().mockResolvedValue([type("tracker", "jira"), type("identity", "entra"), type("mcp", "mcp"), type("documents", "sharepoint")]),
    },
  };
});

describe("the connectors, sorted by what they are (S21-04)", () => {
  it("an MCP server is not a business system, even when it serves a supplier's agent", () => {
    expect(groupConnectors([annuaire, fournisseur, parc])).toEqual({ metier: [annuaire, parc], mcp: [fournisseur] });
  });

  it("a kind is read in plain words; an extension's keeps its name", () => {
    expect(kindLabel("identity")).toBe("directory (identity)");
    expect(kindLabel("mcp")).toBe("MCP server");
    expect(kindLabel("scm")).toBe("source code");
    expect(kindLabel("payroll")).toBe("payroll");
  });

  it("the delivery tools are read per project, in the order of the requirements, without what is not one", () => {
    const [row] = deliveryRows([{ slug: "billing-api", name: "Billing API" }], [
      { data: [outil("cd", "argocd", "error"), outil("tracker", "jira"), outil("notify", "slack")] },
    ]);
    expect(row!.tools).toEqual([
      { kind: "tracker", type: "jira", status: "ok" },
      { kind: "cd", type: "argocd", status: "error" },
    ]);
  });

  it("an unreadable project does not mask the others", () => {
    const rows = deliveryRows(
      [
        { slug: "a", name: "A" },
        { slug: "b", name: "B" },
      ],
      [{ error: new ApiError(403, {}) }, { data: [outil("scm", "github")] }],
    );
    expect(rows.map((l) => l.refusal)).toEqual(["No access", null]);
    expect(rows[1]!.tools).toHaveLength(1);
  });

  it("is one table of every installed connector, the delivery tools folded until asked for", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <OrgConnectorsPage />
      </QueryClientProvider>,
    );
    const table = await screen.findByRole("table", { name: "Installed connectors" });
    for (const name of ["entra-acme", "parc", "supplier-agent"])
      expect(within(table).getByRole("link", { name })).toHaveAttribute("href", `/connectors/installed/${name}`);
    expect(within(table).getAllByText("MCP server")).toHaveLength(1);
    // Each project's delivery tools are read one project at a time: not before the fold is opened.
    expect(api.connectors).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Project delivery tools — configured in each project"));
    expect(await screen.findByTestId("delivery-billing-api")).toHaveTextContent("Work tracker: jira");
    expect(await screen.findByText("No access")).toBeInTheDocument();
  });

  it("declaring offers families of types, never a project's delivery tool (it is set in the project)", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NewConnectorPage />
      </QueryClientProvider>,
    );
    await screen.findAllByRole("option", { name: /entra/ });
    const groups = [...document.querySelectorAll("optgroup")].map((g) => g.getAttribute("label"));
    expect(groups).toEqual(["Business systems (API)", "MCP servers"]);
    expect(screen.queryByRole("option", { name: /jira/ })).toBeNull();
  });

  it("?type=documents/sharepoint preselects the type to declare (the knowledge form links here)", async () => {
    params.set("type", "documents/sharepoint");
    try {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <NewConnectorPage />
        </QueryClientProvider>,
      );
      await screen.findAllByRole("option", { name: /sharepoint/ });
      const select = screen.getByDisplayValue(/sharepoint/) as HTMLSelectElement;
      expect(select.value).toBe("documents/sharepoint");
    } finally {
      params.delete("type");
    }
  });

  it("names the page Installed connectors, points to the catalogues, and adds on a page of its own (S42-06, ADR 0265)", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <OrgConnectorsPage />
      </QueryClientProvider>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Installed connectors" })).toBeInTheDocument();
    expect(screen.queryByText(/Catalogue:/)).toBeNull();
    expect(screen.getByRole("link", { name: "Browse MCP servers" })).toHaveAttribute("href", "/connectors/mcp-servers");
    expect(screen.getByRole("link", { name: "Browse connector types" })).toHaveAttribute("href", "/connectors/types");
    expect(screen.getByText(/Connectors this organisation has installed/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Add a connector" })).toHaveAttribute("href", "/connectors/installed/new");
    // No declaration form folds into the list any more.
    expect(screen.queryByRole("heading", { name: "Declare a connector" })).toBeNull();
  });

  it("the page that adds one points to the libraries and holds the declaration", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NewConnectorPage />
      </QueryClientProvider>,
    );
    const callout = screen.getByTestId("add-from-catalogues");
    expect(callout).toHaveTextContent("Add from the library");
    expect(within(callout).getByRole("link", { name: "Browse MCP servers" })).toHaveAttribute("href", "/connectors/mcp-servers");
    expect(within(callout).getByRole("link", { name: "Browse connector types" })).toHaveAttribute("href", "/connectors/types");
    expect(screen.getByRole("heading", { name: "Declare a connector" })).toBeInTheDocument();
  });

  it("a connector on in many selected projects names three at most, all of them in its title", async () => {
    vi.mocked(api.orgConnector).mockResolvedValueOnce({
      ...annuaire,
      availability: "selected_projects",
      enabled_projects: ["alpha", "bravo", "charlie", "delta"],
    } as OrgConnector);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <InstalledConnectorView org="acme" name="entra-acme" />
      </QueryClientProvider>,
    );
    const note = await screen.findByTestId("on-in-entra-acme");
    expect(note).toHaveTextContent("on in alpha, bravo and 2 more");
    expect(note).toHaveAttribute("title", "alpha, bravo, charlie, delta");
  });

  it("a link written for the former page of cards finds the connector's own page", () => {
    expect(legacyTarget("?connector=entra-acme")).toBe("/connectors/installed/entra-acme?settings=open");
    expect(legacyTarget("?name=github&discovery=3%20tools")).toBe("/connectors/installed/github?discovery=3%20tools");
    expect(legacyTarget("?type=documents/sharepoint")).toBe("/connectors/installed/new?type=documents%2Fsharepoint");
    expect(legacyTarget("")).toBeNull();
  });

  it("says the name's rule and keeps Declare off for a name the API refuses, not a bare 422", async () => {
    params.set("type", "documents/sharepoint");
    try {
      render(
        <QueryClientProvider client={new QueryClient()}>
          <NewConnectorPage />
        </QueryClientProvider>,
      );
      await screen.findAllByRole("option", { name: /sharepoint/ });
      const name = screen.getByPlaceholderText("entra-acme");
      const declare = screen.getByRole("button", { name: "Declare" });
      fireEvent.change(name, { target: { value: "Globex Confluence" } });
      expect(name).toHaveAttribute("aria-invalid", "true");
      expect(name).toHaveAccessibleDescription(/Lowercase letters, digits and dashes/);
      expect(declare).toBeDisabled();
      fireEvent.change(name, { target: { value: "globex-confluence" } });
      expect(name).toHaveAttribute("aria-invalid", "false");
      expect(declare).toBeEnabled();
    } finally {
      params.delete("type");
    }
  });
});
