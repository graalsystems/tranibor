import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrgConnectorsPage from "@/app/connectors/installed/page";
import { api } from "@/lib/api";
import type { EgressOverview, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";
import { pageOf } from "./page";

/**
 * OR-1204-22: the installed connectors are a table (ADR 0265) — name, description, kind, version, tools,
 * sign-in, reach, installed date — searched, sorted and paged, with uninstall and discovery on the ticked
 * rows and a Create button; a row opens the connector's own page, which says its description (editable),
 * version, URL, sign-in, reach and installation, and lists every tool.
 */
const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push, replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnectors: vi.fn(),
      orgConnector: vi.fn(),
      deleteOrgConnector: vi.fn(),
      orgEgress: vi.fn(),
      revokeOrgEgressRule: vi.fn(),
      updateOrgConnector: vi.fn(),
      discoverConnectorOperations: vi.fn(),
      connectorTypes: vi.fn().mockResolvedValue([]),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectors: vi.fn().mockResolvedValue([]),
    },
  };
});

const deploy = {
  name: "deploy-hub",
  kind: "mcp",
  type: "mcp",
  config: { url: "https://deploy-mcp.example/mcp" },
  status: "ok",
  description: "Lists, diffs, syncs and rolls back the applications the platform deploys.",
  description_source: "organisation",
  version: "1.4.0",
  url: "https://deploy-mcp.example/mcp",
  auth_mode: "token",
  availability: "all_projects",
  enabled_projects: [],
  created_at: "2026-11-09T10:00:00Z",
  created_by: "admin@acme.dev",
  operation_count: 8,
  operations: [],
} as unknown as OrgConnector;

const ada = {
  name: "ada",
  kind: "mcp",
  type: "mcp",
  config: { url: "http://ada.svc/mcp" },
  status: "ok",
  description: null,
  description_source: null,
  version: null,
  url: "http://ada.svc/mcp",
  auth_mode: "identity_exchange",
  availability: "selected_projects",
  enabled_projects: ["staffing"],
  created_at: "2026-12-02T10:00:00Z",
  created_by: "admin@acme.dev",
  operation_count: 77,
  operations: [],
} as unknown as OrgConnector;

const velero = {
  name: "backup-velero",
  kind: "mcp",
  type: "mcp",
  config: {},
  status: "deployed",
  description: "Serve Velero backups to the backup plugin's agent.",
  description_source: "plugin",
  version: "0.1.2",
  url: "http://backup-velero.svc:8080/mcp",
  auth_mode: "platform",
  availability: "all_projects",
  created_at: "2026-12-02T10:00:00Z",
  created_by: "plugin:backup-velero",
  operation_count: 12,
  operations: [
    { name: "list_backups", access: "read", policy: "allowed", groups: [] },
    { name: "trigger_backup", access: "write", policy: "approval", groups: [] },
  ],
  server: { plugin: "backup-velero", version: "0.1.2", server: "backup-velero", config_schema: {}, secret_fields: [] },
} as unknown as OrgConnector;

const ALL = [deploy, ada, velero];

function list() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgConnectorsPage />
    </QueryClientProvider>,
  );
}

/** The organisation's hosts: one only deploy-hub uses, one it shares; `left`: once deploy-hub is gone. */
function hosts(canDecide: boolean, left = false, origin = "org-connector:deploy-hub"): EgressOverview {
  const uses = [{ kind: "connector" as const, name: "deploy-hub", ref: "deploy-hub" }];
  const rule = { ports: [443], used_by: ["api" as const], status: "allowed" as const, origin };
  return {
    mode: "enforce",
    ceiling: {},
    can_decide: canDecide,
    requests: [],
    rules: [
      { ...rule, id: "h1", host: "deploy-mcp.example", uses: left ? [] : uses, unused: left, sole_use: !left },
      { ...rule, id: "h2", host: "shared.example", uses: [...uses, { kind: "knowledge_source", name: "Docs", ref: "docs" }] },
    ],
  };
}

const rowOf = (name: string) => screen.getByRole("link", { name }).closest("tr") as HTMLElement;

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf(ALL));
  vi.mocked(api.orgConnector).mockImplementation(async (_org, name) => ALL.find((c) => c.name === name)!);
  vi.mocked(api.deleteOrgConnector).mockResolvedValue(undefined);
  vi.mocked(api.revokeOrgEgressRule).mockResolvedValue({} as never);
  vi.mocked(api.orgEgress).mockResolvedValue(hosts(false));
  vi.mocked(api.updateOrgConnector).mockResolvedValue(deploy);
  vi.mocked(api.discoverConnectorOperations).mockResolvedValue({ added: ["new_tool"], changed: [], removed: [], unchanged: 7 });
});

describe("the installed connectors' table", () => {
  it("shows each connector's description, kind, version, tools, sign-in, reach and installation", async () => {
    list();
    await screen.findByRole("table", { name: "Installed connectors" });
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers).toEqual(
      expect.arrayContaining(["Name", "Description", "Kind", "Version", "Tools", "Sign-in", "Available to", "Installed"]),
    );
    const row = within(rowOf("deploy-hub"));
    expect(row.getByText(deploy.description!)).toBeInTheDocument();
    expect(row.getByText("1.4.0")).toBeInTheDocument();
    expect(row.getByText("8")).toBeInTheDocument();
    expect(row.getByText("Static token")).toBeInTheDocument();
    expect(row.getByText("Every project")).toBeInTheDocument();
    const other = within(rowOf("ada"));
    expect(other.getByText("77")).toBeInTheDocument();
    expect(other.getByText("Each person's identity (token exchange)")).toBeInTheDocument();
    expect(other.getByText("Selected projects")).toHaveAttribute("title", "staffing");
    expect(screen.getByRole("link", { name: "ada" })).toHaveAttribute("href", "/connectors/installed/ada");
  });

  it("finds a connector by a word of its description, and sorts on a column", async () => {
    list();
    await screen.findByRole("table");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "velero" } });
    expect(screen.queryByRole("link", { name: "ada" })).toBeNull();
    expect(screen.getByRole("link", { name: "backup-velero" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Tools" }));
    const names = screen.getAllByRole("link").filter((a) => a.closest("tbody")).map((a) => a.textContent);
    expect(names).toEqual(["deploy-hub", "backup-velero", "ada"]);
  });

  it("uninstalls the ticked connectors once confirmed, and never a plugin's server", async () => {
    list();
    await screen.findByRole("table");
    const uninstall = screen.getByRole("button", { name: "Uninstall" });
    expect(uninstall).toBeDisabled();
    fireEvent.click(within(rowOf("backup-velero")).getByRole("checkbox"));
    expect(uninstall).toBeDisabled();
    fireEvent.click(within(rowOf("backup-velero")).getByRole("checkbox"));
    fireEvent.click(within(rowOf("ada")).getByRole("checkbox"));
    fireEvent.click(within(rowOf("deploy-hub")).getByRole("checkbox"));
    fireEvent.click(uninstall);
    const confirmation = await screen.findByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Uninstall these 2 connectors");
    expect(api.deleteOrgConnector).not.toHaveBeenCalled();
    fireEvent.click(within(confirmation).getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(api.deleteOrgConnector).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.deleteOrgConnector).mock.calls.map(([, name]) => name).sort()).toEqual(["ada", "deploy-hub"]);
  });

  it("asks the ticked servers for their tools again and says what each found", async () => {
    list();
    await screen.findByRole("table");
    fireEvent.click(within(rowOf("ada")).getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Discover tools" }));
    expect(await screen.findByTestId("bulk-outcome")).toHaveTextContent(/^ada: /);
    expect(api.discoverConnectorOperations).toHaveBeenCalledWith("acme", "ada");
  });

  it("opens a dedicated page to add one", async () => {
    list();
    expect(await screen.findByRole("link", { name: "Add a connector" })).toHaveAttribute("href", "/connectors/installed/new");
  });
});

describe("an installed connector's page", () => {
  it("says what it is, its version, URL, sign-in, reach and who installed it", async () => {
    showConnector("deploy-hub");
    expect(await screen.findByTestId("connector-description")).toHaveTextContent(deploy.description!);
    expect(screen.getByTestId("connector-version")).toHaveTextContent("1.4.0");
    expect(screen.getByTestId("connector-url")).toHaveTextContent("https://deploy-mcp.example/mcp");
    expect(screen.getByTestId("connector-auth")).toHaveTextContent("Static token");
    expect(screen.getByTestId("connector-installed")).toHaveTextContent("by admin@acme.dev");
    expect(screen.getByRole("link", { name: "Installed connectors" })).toHaveAttribute("href", "/connectors/installed");
  });

  it("lists every tool with its policy", async () => {
    showConnector("backup-velero");
    expect(await screen.findByRole("heading", { name: "Tools (12)" })).toBeInTheDocument();
    const table = await screen.findByTestId("operations-backup-velero");
    expect(within(table).getByText("list_backups")).toBeInTheDocument();
    expect(within(table).getByText("trigger_backup")).toBeInTheDocument();
  });

  it("shows its plugin's description as such, and an administrator writes the organisation's own", async () => {
    showConnector("backup-velero");
    const description = await screen.findByTestId("connector-description");
    expect(description).toHaveTextContent("From its plugin. Write your own to replace it.");
    fireEvent.click(within(description).getByRole("button", { name: "Edit description" }));
    fireEvent.change(screen.getByLabelText("Description"), { target: { value: "Our cluster backups." } });
    fireEvent.click(screen.getByRole("button", { name: "Save the description" }));
    await waitFor(() =>
      expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "backup-velero", { description: "Our cluster backups." }),
    );
  });

  it("clears the organisation's description to give the plugin's or the server's back", async () => {
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Edit description" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear it" }));
    await waitFor(() =>
      expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "deploy-hub", { description: "" }),
    );
  });

  it("says when the version is not known yet, and shows the API's refusal of a description", async () => {
    vi.mocked(api.updateOrgConnector).mockRejectedValue(new Error("only the organisation's administrator"));
    showConnector("ada");
    expect(await screen.findByText(/Not known yet/)).toBeInTheDocument();
    expect(screen.getByText("No description yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit description" }));
    fireEvent.change(screen.getByLabelText("Description"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the description" }));
    expect(await screen.findByText("only the organisation's administrator")).toBeInTheDocument();
  });

  it("gives a connector a name people read and a link, the technical name staying beside it", async () => {
    showConnector("ada");
    fireEvent.click(await screen.findByRole("button", { name: "Rename or link" }));
    fireEvent.change(screen.getByLabelText("Name people read"), { target: { value: " Staffing " } });
    fireEvent.change(screen.getByLabelText("Link to the application"), { target: { value: "https://ada.test" } });
    vi.mocked(api.orgConnector).mockResolvedValue({
      ...ada,
      title: "Staffing",
      title_source: "organisation",
      website_url: "https://ada.test",
      website_url_source: "organisation",
    } as OrgConnector);
    fireEvent.click(screen.getByRole("button", { name: "Save the name and link" }));
    await waitFor(() =>
      expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "ada", {
        title: "Staffing",
        website_url: "https://ada.test",
      }),
    );
    expect(await screen.findByRole("heading", { name: "Staffing" })).toBeInTheDocument();
    const naming = screen.getByTestId("connector-naming");
    expect(within(naming).getByRole("link", { name: /Staffing/ })).toHaveAttribute("href", "https://ada.test");
    expect(naming).toHaveTextContent("ada");
  });

  it("uninstalls after a confirmation and goes back to the list", async () => {
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    expect(api.deleteOrgConnector).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(api.deleteOrgConnector).toHaveBeenCalledWith("acme", "deploy-hub"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/connectors/installed"));
  });

  it("offers to revoke the host only this connector uses, and revokes it once the connector is gone", async () => {
    vi.mocked(api.orgEgress).mockResolvedValueOnce(hosts(true)).mockResolvedValue(hosts(true, true));
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    const offer = await screen.findByRole("checkbox", { name: /Also revoke deploy-mcp.example: nothing else/ });
    expect(offer).toBeChecked();
    expect(screen.getByTestId("confirmation")).not.toHaveTextContent("shared.example");
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/connectors/installed"));
    expect(vi.mocked(api.revokeOrgEgressRule).mock.calls).toEqual([["acme", "h1"]]);
    const order = (fn: unknown) => vi.mocked(fn as () => void).mock.invocationCallOrder[0]!;
    expect(order(api.deleteOrgConnector)).toBeLessThan(order(api.revokeOrgEgressRule));
  });

  it("leaves the host open when asked to, or when something else came to use it, and never offers it to who may not decide", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(hosts(true)); // read again: still used
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    await screen.findByTestId("close-hosts");
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    cleanup();
    push.mockClear();
    vi.mocked(api.orgEgress).mockReset().mockResolvedValueOnce(hosts(true)).mockResolvedValue(hosts(true, true));
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /Also revoke/ }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(api.revokeOrgEgressRule).not.toHaveBeenCalled();
    cleanup();
    vi.mocked(api.orgEgress).mockReset().mockResolvedValue(hosts(false));
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    expect(screen.queryByTestId("close-hosts")).toBeNull();
  });

  it("says that the connector is gone when its host could not be revoked", async () => {
    vi.mocked(api.orgEgress).mockResolvedValueOnce(hosts(true)).mockResolvedValue(hosts(true, true));
    vi.mocked(api.revokeOrgEgressRule).mockRejectedValue(new Error("no longer allowed"));
    showConnector("deploy-hub");
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    await screen.findByTestId("close-hosts");
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    expect(await screen.findByText(/Uninstalled\. Some hosts stay open.*deploy-mcp\.example: no longer allowed/)).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("names the hosts opened for a connector that moved, and revokes them", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(hosts(true, true));
    showConnector("deploy-hub");
    const note = await screen.findByTestId("hosts-no-longer-used");
    expect(note).toHaveTextContent("deploy-mcp.example was opened for this connector, which no longer uses it.");
    fireEvent.click(within(note).getByRole("button", { name: "Revoke" }));
    fireEvent.click(within(await screen.findByTestId("confirmation")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(api.revokeOrgEgressRule).toHaveBeenCalledWith("acme", "h1"));
    cleanup();
    vi.mocked(api.orgEgress).mockResolvedValue(hosts(true, true, "org-connector:ada"));
    showConnector("deploy-hub");
    await screen.findByRole("button", { name: "Uninstall" });
    expect(screen.queryByTestId("hosts-no-longer-used")).toBeNull();
  });

  it("says so when the organisation has no connector of that name", async () => {
    const { ApiError } = await import("@/lib/api");
    vi.mocked(api.orgConnector).mockRejectedValue(new ApiError(404, { title: "Not found", detail: "no connector" }));
    showConnector("gone");
    expect(await screen.findByText("No connector gone in this organisation.")).toBeInTheDocument();
  });
});
