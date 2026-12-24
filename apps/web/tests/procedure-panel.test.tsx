import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { ConnectorForm } from "@/components/project-settings/connector-form";
import { api } from "@/lib/api";
import { connectorTargets, markSeen, presetOfMcpUrl, hostOf, wasSeen, withFieldHelp } from "@/lib/procedures";
import { installedPlugins, serverConnectorOf } from "@/mocks/plugins";
import { proceduresApi } from "@/mocks/procedures";
import type { ConnectorType, Procedure } from "@/lib/types";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, listProcedures: vi.fn(), getProcedure: vi.fn() } };
});

/** The real procedures, as the mock API serves them: the panel is tested against what ships. */
function serve() {
  vi.mocked(api.listProcedures).mockImplementation(async (query = {}) => {
    const params = new URLSearchParams(Object.entries(query).filter(([, v]) => v) as [string, string][]);
    return proceduresApi("GET", `/procedures?${params}`) as never;
  });
  vi.mocked(api.getProcedure).mockImplementation(
    async (id, project) => proceduresApi("GET", `/procedures/${id}${project ? `?project=${project}` : ""}`) as never,
  );
}

const view = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  document.body.className = "";
  serve();
});

describe("the setup procedure panel (S39-23b)", () => {
  it("opens by itself the first time, at the first section, with the procedure's title", async () => {
    view(<ProcedurePanel target="connector:documents/sharepoint" />);
    const panel = await screen.findByTestId("procedure-panel");
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveTextContent("Connect SharePoint and OneDrive");
    const sections = within(panel).getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(sections.slice(0, 2)).toEqual(["Before you start", "At Microsoft"]);
    expect(within(panel).getByTestId("procedure-section-fails")).toHaveTextContent("AADSTS7000215");
    expect(wasSeen("connector.documents.sharepoint")).toBe(true);
  });

  it("lies over the form without taking the focus when it opened by itself, and below 1024 px a press in the form closes it (S91-36)", async () => {
    vi.spyOn(window, "innerWidth", "get").mockReturnValue(800);
    view(
      <form aria-label="Add a connector">
        <input aria-label="Name" />
        <ProcedurePanel target="connector:documents/sharepoint" />
      </form>,
    );
    const name = screen.getByLabelText("Name");
    name.focus();
    const panel = await screen.findByRole("dialog", { name: "Connect SharePoint and OneDrive" });
    expect(panel).toBe(screen.getByTestId("procedure-panel"));
    expect(screen.getByRole("form", { name: "Add a connector" })).not.toContainElement(panel);
    expect(name).toHaveFocus();
    // Its own button toggles it: pressing it is not a press outside.
    const button = screen.getByRole("button", { name: "How to set this up" });
    fireEvent.pointerDown(button);
    expect(screen.getByTestId("procedure-panel")).toBeInTheDocument();
    fireEvent.pointerDown(name);
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    // Asked for, it takes the focus; Escape closes it and gives it back.
    button.focus();
    fireEvent.click(button);
    expect(screen.getByTestId("procedure-panel")).toContainElement(document.activeElement as HTMLElement);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    expect(button).toHaveFocus();
  });

  it("from 1024 px up keeps the form it explains beside it: the fields clear the panel, and a press in the form leaves it open (S91-37)", async () => {
    vi.spyOn(window, "innerWidth", "get").mockReturnValue(1280);
    // The panel is 416 px wide and the form ends at 1250 px: 386 px of the form lie under it, plus the gap.
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.dataset.testid === "procedure-panel" ? 416 : 0;
    });
    vi.spyOn(HTMLFormElement.prototype, "getBoundingClientRect").mockReturnValue({ right: 1250 } as DOMRect);
    view(
      <form aria-label="Add a connector" style={{ paddingRight: "4px" }}>
        <input aria-label="Name" />
        <ProcedurePanel target="connector:documents/sharepoint" />
      </form>,
    );
    await screen.findByTestId("procedure-panel");
    const form = screen.getByRole("form", { name: "Add a connector" });
    expect(form.style.paddingRight).toBe(`${1250 - (1280 - 416) + 16}px`);
    fireEvent.pointerDown(screen.getByLabelText("Name"));
    expect(screen.getByTestId("procedure-panel")).toBeInTheDocument();
    // A press outside the form still closes it, and the form gets its own padding back.
    fireEvent.pointerDown(document.body);
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    expect(form.style.paddingRight).toBe("4px");
    expect(form).not.toHaveAttribute("data-side-panel-keep");
    vi.restoreAllMocks();
    serve();
  });

  it("does not open again for someone who has seen it, but stays one click away", async () => {
    markSeen("connector.documents.sharepoint");
    view(<ProcedurePanel target="connector:documents/sharepoint" />);
    const button = await screen.findByRole("button", { name: "How to set this up" });
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    fireEvent.click(button);
    expect(screen.getByTestId("procedure-panel")).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByTestId("procedure-close"));
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
  });

  it("opens by itself only when asked to", async () => {
    view(<ProcedurePanel target="connector:documents/sharepoint" autoOpen={false} />);
    await screen.findByRole("button", { name: "How to set this up" });
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    expect(wasSeen("connector.documents.sharepoint")).toBe(false);
  });

  it("shows this platform's webhook address in a copy box", async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
    view(<ProcedurePanel target="connector:tracker/jira" />);
    const box = await screen.findByTestId("procedure-value-webhook_url:jira");
    expect(box).toHaveTextContent("https://tranibor.example.com/api/v1/webhooks/jira");
    expect(box).toHaveTextContent("Webhook URL for jira");
    fireEvent.click(within(box).getByRole("button", { name: /Copy/ }));
    await waitFor(() => expect(write).toHaveBeenCalledWith("https://tranibor.example.com/api/v1/webhooks/jira"));
    await within(box).findByRole("button", { name: /Copy/ }).then((b) => expect(b).toHaveTextContent("Copied"));
  });

  it("gives the project's own webhook address to an in-house tool, and says where the id goes without one (ADR 0378)", async () => {
    const target = "connector:tracker/tracker-profile";
    const { unmount } = view(<ProcedurePanel target={target} project="p-42" />);
    const box = await screen.findByTestId("procedure-value-tracker_webhook_url");
    expect(box).toHaveTextContent("https://tranibor.example.com/api/v1/webhooks/trackers/p-42");
    expect(box).toHaveTextContent("Webhook URL of this project");
    unmount();
    view(<ProcedurePanel target={target} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    expect(await screen.findByTestId("procedure-value-tracker_webhook_url")).toHaveTextContent("/trackers/<project id>");
  });

  it("a project's connector form asks for its procedure with the project's id (ADR 0378)", async () => {
    const type = {
      kind: "tracker",
      type: "tracker-profile",
      display: "Custom tracker (tracker profile)",
      config_schema: { type: "object", properties: { url: { type: "string" } }, required: ["url"] },
      capabilities: ["tracker"],
      secret_fields: ["token"],
    } as unknown as ConnectorType;
    view(
      <ConnectorForm
        types={[type]}
        project={{ id: "p-42", slug: "acme", config: {} }}
        onSave={async () => undefined}
        onSecret={async () => undefined}
        onClearSecret={async () => undefined}
      />,
    );
    expect(await screen.findByTestId("procedure-value-tracker_webhook_url")).toHaveTextContent("/trackers/p-42");
  });

  it("lists the fields, the hosts to open and the vendor's own documents as links", async () => {
    view(<ProcedurePanel target="connector:documents/sharepoint" />);
    const panel = await screen.findByTestId("procedure-panel");
    expect(within(panel).getByTestId("procedure-fields")).toHaveTextContent("client_secret");
    expect(within(panel).getByTestId("procedure-egress")).toHaveTextContent("graph.microsoft.com");
    const link = within(within(panel).getByTestId("procedure-vendor-docs")).getAllByRole("link")[0]!;
    expect(link.getAttribute("href")).toMatch(/^https:\/\//);
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("renders a link that is not among the vendor documents as plain text", async () => {
    const crafted = {
      id: "connector.demo.thing",
      title: "A thing",
      version: 1,
      audience: "org_admin",
      applies_to: { connector: "demo/thing" },
      link: null,
      reviewed: "2026-10-16",
      sections: [
        {
          key: "before",
          title: "Before you start",
          markdown: "[ok](https://vendor.example/docs) and [bad](https://evil.example/x) and [js](javascript:alert(1))",
        },
      ],
      values: {},
      egress: [],
      fields: {},
      vendor_docs: [{ title: "Vendor", url: "https://vendor.example/docs" }],
      origin: "shipped",
    } as unknown as Procedure;
    vi.mocked(api.listProcedures).mockResolvedValue([crafted] as never);
    vi.mocked(api.getProcedure).mockResolvedValue(crafted);
    view(<ProcedurePanel target="connector:demo/thing" />);
    const section = await screen.findByTestId("procedure-section-before");
    expect(within(section).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["https://vendor.example/docs"]);
    expect(section).toHaveTextContent("ok and bad and js");
  });

  it("switches to a preset when the lookup names one", async () => {
    const generic = view(<ProcedurePanel target="connector:mcp/mcp" autoOpen={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    expect(screen.getByTestId("procedure-panel")).toHaveTextContent("Connect an MCP server");
    generic.unmount();
    view(<ProcedurePanel target="connector:mcp/mcp" preset="atlassian-rovo" autoOpen={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    const panel = screen.getByTestId("procedure-panel");
    expect(panel).toHaveTextContent("Rovo MCP Server");
    expect(panel).toHaveTextContent("https://mcp.atlassian.com/v2/mcp");
  });

  it("renders nothing when there is no procedure, or when the API cannot be reached", async () => {
    vi.mocked(api.listProcedures).mockResolvedValue([]);
    const none = view(<ProcedurePanel target="connector:nothing/here" />);
    await waitFor(() => expect(api.listProcedures).toHaveBeenCalled());
    expect(none.container).toBeEmptyDOMElement();
    none.unmount();
    vi.mocked(api.listProcedures).mockRejectedValue(new Error("down"));
    const down = view(<ProcedurePanel target="connector:documents/sharepoint" />);
    await waitFor(() => expect(api.listProcedures).toHaveBeenCalledTimes(2));
    expect(down.container).toBeEmptyDOMElement();
  });

  it("skips the lookup when the caller names the procedure", async () => {
    view(<ProcedurePanel target="connector:mcp/mcp" procedure="connector.mcp.mcp.atlassian-rovo" autoOpen={false} />);
    await screen.findByRole("button", { name: "How to set this up" });
    expect(api.listProcedures).not.toHaveBeenCalled();
    expect(api.getProcedure).toHaveBeenCalledWith("connector.mcp.mcp.atlassian-rovo");
  });

  it("keeps one panel open at a time, over the page without reflowing it", async () => {
    view(
      <>
        <ProcedurePanel target="source:confluence" autoOpen={false} />
        <ProcedurePanel target="connector:documents/confluence" label="Set up the connector" autoOpen={false} />
      </>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    expect(screen.getByTestId("procedure-panel")).toHaveTextContent("Confluence space or page tree");
    // Opening help never moves the page under it (the form being filled in stays where it was).
    expect(document.body.className).toBe("");
    expect(document.body.getAttribute("style")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Set up the connector" }));
    expect(screen.getAllByTestId("procedure-panel")).toHaveLength(1);
    expect(screen.getByTestId("procedure-panel")).toHaveTextContent("Connect Confluence Cloud");
    fireEvent.click(screen.getByTestId("procedure-close"));
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
  });

  it("closes on Escape", async () => {
    view(<ProcedurePanel target="source:confluence" autoOpen={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    expect(screen.getByTestId("procedure-panel")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
  });

  it("works every time when the browser's storage is blocked", async () => {
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    view(<ProcedurePanel target="connector:documents/sharepoint" />);
    expect(await screen.findByTestId("procedure-panel")).toBeInTheDocument();
    spy.mockRestore();
    set.mockRestore();
  });
});

describe("the panel's documentation page and the form's own help (S58-27)", () => {
  it("links the page of the documentation site, in a new tab", async () => {
    view(<ProcedurePanel target="connector:cd/argocd" />);
    const link = await screen.findByTestId("procedure-docs");
    expect(link.getAttribute("href")).toMatch(/^https:\/\/.+\/connectors\/cd\/argocd$/);
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("links nothing for a procedure the site does not publish", async () => {
    view(<ProcedurePanel target={connectorTargets(serverConnectorOf("servicenow", "0.1.0", "servicenow"))} />);
    await screen.findByTestId("procedure-panel");
    expect(screen.queryByTestId("procedure-docs")).toBeNull();
  });

  it("says under each field of the connector, secrets included, what to put in it", async () => {
    const type = {
      kind: "cd",
      type: "argocd",
      display: "Argo CD",
      available: true,
      config_schema: { type: "object", properties: { base_url: { type: "string" }, app_pattern: { type: "string", description: "its own sentence" } } },
      capabilities: [],
      secret_fields: ["token"],
      pooled_fields: [],
    } as unknown as ConnectorType;
    markSeen("connector.cd.argocd");
    const nothing = async () => undefined;
    view(<ConnectorForm types={[type]} onSave={nothing} onSecret={nothing} onClearSecret={nothing} />);
    const help = (proceduresApi("GET", "/procedures/connector.cd.argocd") as Procedure).fields;
    expect(await screen.findByText(help.base_url!)).toBeInTheDocument();
    expect(screen.getByText(help.token!)).toBeInTheDocument();
    expect(screen.getByText("its own sentence")).toBeInTheDocument();
    expect(screen.queryByText(help.app_pattern!)).toBeNull();
  });

  it("leaves a field that already explains itself, and one the procedure does not name", () => {
    const schema = { properties: { a: { type: "string" }, b: { type: "string", description: "mine" }, c: { type: "string", "x-help": "mine" }, d: { type: "string" } } };
    const out = withFieldHelp(schema as never, { a: "yours", b: "yours", c: "yours" }).properties as Record<string, Record<string, unknown>>;
    expect(out.a!["x-help"]).toBe("yours");
    expect(out.b).toEqual(schema.properties.b);
    expect(out.c).toEqual(schema.properties.c);
    expect(out.d).toEqual(schema.properties.d);
  });
});

describe("what picks a preset", () => {
  it("knows Atlassian's Rovo MCP address and nothing else", () => {
    expect(presetOfMcpUrl("https://mcp.atlassian.com/v2/mcp")).toBe("atlassian-rovo");
    expect(presetOfMcpUrl("https://mcp.atlassian.com/v1/mcp")).toBe("atlassian-rovo");
    expect(presetOfMcpUrl("https://mcp.example.com/mcp")).toBeUndefined();
    expect(presetOfMcpUrl(undefined)).toBeUndefined();
    expect(presetOfMcpUrl("not a url")).toBeUndefined();
  });

  it("reads the host of an agent card address", () => {
    expect(hostOf("https://A2A.Atlassian.com/.well-known/agent.json")).toBe("a2a.atlassian.com");
    expect(hostOf("")).toBeUndefined();
  });
});

describe("the procedure of a plugin's server (S84-06, ADR 0215)", () => {
  const servicenow = serverConnectorOf("servicenow", "0.1.0", "servicenow");

  it("asks the plugin's name, then the server's, then the generic MCP server", () => {
    expect(connectorTargets(servicenow)).toEqual(["connector:mcp/servicenow", "connector:mcp/mcp"]);
    expect(connectorTargets({ kind: "mcp", type: "mcp", server: { plugin: "procurement-operations", server: "purchasing" } })).toEqual([
      "connector:mcp/procurement-operations",
      "connector:mcp/purchasing",
      "connector:mcp/mcp",
    ]);
    // Without the `server` field, the installer's mark says the same.
    expect(connectorTargets({ kind: "mcp", type: "mcp", catalogue_entry: "plugin:microsoft-365-desk/desk@0.3.0" })).toEqual([
      "connector:mcp/microsoft-365-desk",
      "connector:mcp/desk",
      "connector:mcp/mcp",
    ]);
    expect(connectorTargets({ kind: "mcp", type: "mcp", catalogue_entry: "atlassian" })).toEqual(["connector:mcp/mcp"]);
    expect(connectorTargets({ kind: "tracker", type: "jira" })).toEqual(["connector:tracker/jira"]);
  });

  it("shows the plugin's own procedure on its server's connector, not the generic one", async () => {
    view(<ProcedurePanel target={connectorTargets(servicenow)} autoOpen={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    const panel = screen.getByTestId("procedure-panel");
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveTextContent("Connect a ServiceNow instance");
    expect(within(panel).getByTestId("procedure-value-plugin_webhook_url:servicenow/servicenow")).toHaveTextContent(
      "https://tranibor.example.com/api/v1/webhooks/plugins/acme/servicenow/servicenow",
    );
    expect(api.listProcedures).toHaveBeenCalledTimes(1);
    expect(api.listProcedures).toHaveBeenCalledWith({ for: "connector:mcp/servicenow", card_host: undefined, preset: undefined });
  });

  it("falls back to the generic MCP server procedure when the plugin ships none", async () => {
    const hello = serverConnectorOf("hello", "1.0.0", "greeter");
    view(<ProcedurePanel target={connectorTargets(hello)} autoOpen={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "How to set this up" }));
    expect(screen.getByTestId("procedure-panel")).toHaveTextContent("Connect an MCP server");
    expect(vi.mocked(api.listProcedures).mock.calls.map(([query]) => query?.for)).toEqual([
      "connector:mcp/hello",
      "connector:mcp/greeter",
      "connector:mcp/mcp",
    ]);
  });

  it("stops at an error rather than show a procedure for something else", async () => {
    vi.mocked(api.listProcedures).mockRejectedValueOnce(new Error("down"));
    const { container } = view(<ProcedurePanel target={connectorTargets(servicenow)} fallback={<span>no help</span>} />);
    await waitFor(() => expect(container).toHaveTextContent("no help"));
    // The error stops the walk: no second target is asked, and nothing is opened.
    expect(api.listProcedures).toHaveBeenCalledTimes(1);
    expect(api.getProcedure).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "How to set this up" })).toBeNull();
  });

  it("the mock API lists a plugin's procedure only while the plugin is installed", () => {
    expect(proceduresApi("GET", "/procedures?for=connector%3Amcp%2Fservicenow")).toEqual([
      expect.objectContaining({ id: "connector.mcp.servicenow" }),
    ]);
    expect(proceduresApi("GET", "/procedures?for=connector%3Amcp%2Fhello")).toEqual([]);
    const at = installedPlugins.findIndex((p) => p.name === "servicenow");
    const [servicenowPlugin] = installedPlugins.splice(at, 1);
    try {
      expect(proceduresApi("GET", "/procedures?for=connector%3Amcp%2Fservicenow")).toEqual([]);
    } finally {
      installedPlugins.splice(at, 0, servicenowPlugin!);
    }
  });
});
