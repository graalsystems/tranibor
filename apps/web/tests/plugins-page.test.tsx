import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PluginsPage from "@/app/library/plugins/page";
import InstalledPluginPage from "@/app/library/plugins/installed/page";
import { ApiError } from "@/lib/api";
import { isPending, shortDigest, trustLabel } from "@/lib/plugins";
import type { InstalledPlugin, MeDto, PluginApproval, PluginProfile, PluginServerInstance, PluginSource } from "@/lib/types";
import { proceduresApi } from "@/mocks/procedures";

/**
 * S43-08: Catalogue → Plugins. Install answers 201 or 202 (a second administrator), the approval the API
 * refuses to the one who asked shows its error, upgrade and uninstall say what they did (the kept list),
 * a server says its connector's state with a link to configure it, and a member reads without a gesture.
 */
const { api, session, push, search } = vi.hoisted(() => ({
  api: {
    plugins: vi.fn(),
    checkPluginUpdates: vi.fn(),
    pluginSources: vi.fn(),
    pluginApprovals: vi.fn(),
    pluginProfiles: vi.fn(),
    pluginServerInstances: vi.fn(),
    createPluginServerInstance: vi.fn(),
    deletePluginServerInstance: vi.fn(),
    installPlugin: vi.fn(),
    upgradePlugin: vi.fn(),
    uninstallPlugin: vi.fn(),
    approvePlugin: vi.fn(),
    getProcedure: vi.fn(),
  },
  session: { me: null as MeDto | null },
  push: vi.fn(),
  search: { value: "" },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/library/plugins",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(search.value),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: session.me }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

const ADMIN: MeDto = {
  id: "u1",
  email: "augustin@acme.dev",
  display_name: "Augustin",
  memberships: [{ org: "acme", role: "org_admin", user_id: "u1", email: "augustin@acme.dev" }],
};
const MEMBER: MeDto = {
  id: "u3",
  email: "marc@acme.dev",
  display_name: "Marc",
  memberships: [{ org: "acme", role: "viewer", user_id: "u3", email: "marc@acme.dev" }],
};

const DIGEST = `sha256:${"ab12".repeat(16)}`;

function installed(name: string, extra: Partial<InstalledPlugin> = {}): InstalledPlugin {
  return {
    name,
    version: "1.0.0",
    source: "northwind",
    digest: DIGEST,
    publisher: "GRAAL.SYSTEMS SAS",
    license: "Apache-2.0",
    description: `the ${name} plugin`,
    default: false,
    contents: { agents: [], skills: [], templates: [], evals: [], procedures: [], servers: [] },
    installed_by: "augustin@acme.dev",
    installed_at: "2026-10-25T10:00:00Z",
    latest: null,
    ...extra,
  };
}

const SOURCES: PluginSource[] = [
  {
    name: "northwind",
    index: "oci://registry.example/tranibor-agents/index:stable",
    trust: { mode: "keyless", identity: "https://github.com/example/tranibor-agents/.*", issuer: "https://token.actions.githubusercontent.com" },
    plugins: [
      {
        name: "hello",
        description: "one of everything",
        versions: [
          { version: "1.1.0", core: ">=0.22.0", admissible: false },
          { version: "1.0.0", core: ">=0.20.0", admissible: true },
        ],
      },
      { name: "notes", description: null, versions: [{ version: "0.3.0", core: ">=0.20.0", admissible: true }] },
      { name: "triage", description: null, versions: [{ version: "1.2.0", core: ">=0.20.0", admissible: true }] },
    ],
    error: null,
    approval: { single: [] },
  },
  {
    name: "partner",
    index: "https://plugins.partner.example/index.yaml",
    trust: { mode: "key", key_fingerprint: "sha256:9c2e" },
    plugins: [],
    error: "fetch: plugins.partner.example did not answer",
    approval: { single: [] },
  },
];

const SERVICENOW = installed("servicenow", {
  version: "0.1.0",
  default: true,
  installed_by: null,
  latest: "0.2.0",
  contents: {
    agents: ["incident-triager"],
    skills: ["encoded-queries"],
    templates: ["plugin:servicenow/incident-flow"],
    evals: ["incident-triager/triage.yaml"],
    procedures: ["connector.mcp.servicenow"],
    servers: ["servicenow"],
  },
});
const TRIAGE = installed("triage", {
  latest: "1.2.0",
  contents: { agents: ["triage-bot", "triage-lead"], skills: ["sizing"], templates: [], evals: [], procedures: [], servers: [] },
});

const WAITING: PluginApproval = {
  id: "pa-1",
  action: "install",
  source: "northwind",
  name: "hello",
  version: "1.0.0",
  digest: DIGEST,
  reason: "it brings the server `hello`",
  default: false,
  requested_by: "augustin@acme.dev",
  status: "pending",
  decided_by: null,
  created_at: "2026-10-28T09:00:00Z",
  decided_at: null,
};

const instance = (name: string, extra: Partial<PluginServerInstance> = {}): PluginServerInstance => ({
  name,
  server: "servicenow",
  default: name === "servicenow",
  state: "unconfigured",
  status: "unconfigured",
  last_error: null,
  ...extra,
});
const DEFAULT_INSTANCE = instance("servicenow");
const PROFILE: PluginProfile = {
  name: "itsm",
  plugin: "servicenow",
  profile: "servicenow/itsm@1",
  version: 1,
  description: "tickets, whatever the product",
  tools: [{ name: "list_tickets", access: "read", description: null }],
  implementations: [{ plugin: "servicenow", server: "servicenow", instances: [DEFAULT_INSTANCE] }],
};

beforeEach(() => {
  search.value = "";
  for (const fn of Object.values(api)) fn.mockReset();
  session.me = ADMIN;
  api.plugins.mockResolvedValue({ items: [SERVICENOW, TRIAGE] });
  api.pluginSources.mockResolvedValue({ sources: SOURCES });
  api.pluginApprovals.mockResolvedValue({ items: [WAITING] });
  api.pluginProfiles.mockResolvedValue({ items: [PROFILE] });
  api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE] });
  push.mockReset();
  api.getProcedure.mockImplementation(async (id: string) => proceduresApi("GET", `/procedures/${id}`));
});

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PluginsPage />
    </QueryClientProvider>,
  );
}

/** An installed plugin's own page (rule A, ADR 0265), where its former card now is. */
function pluginPage(name: string) {
  search.value = `name=${encodeURIComponent(name)}`;
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <InstalledPluginPage />
    </QueryClientProvider>,
  );
}

describe("the plugins page's pure parts", () => {
  it("tells a 202 from a 201 by its status, shortens a digest and says a trust policy", () => {
    expect(isPending({ status: "pending_approval", approval_id: "x", reason: "r" })).toBe(true);
    expect(isPending(SERVICENOW)).toBe(false);
    expect(shortDigest(DIGEST)).toBe("sha256:ab12ab12ab12");
    expect(trustLabel(SOURCES[0]!.trust)).toMatch(/tranibor-agents.*token\.actions/);
    expect(trustLabel(SOURCES[1]!.trust)).toContain("sha256:9c2e");
    expect(trustLabel({ mode: "none" })).toMatch(/Offline/);
  });
});

describe("Catalogue → Plugins", () => {
  it("lists sources, what they offer, and the installed plugins as a table whose rows open their page", async () => {
    page();
    const row = await screen.findByTestId("installed-servicenow");
    expect(row.tagName).toBe("TR");
    expect(row).toHaveTextContent("Default");
    expect(row).toHaveTextContent("0.2.0 available");
    expect(row).toHaveTextContent("the platform (a default plugin)");
    expect(row).toHaveTextContent("Agents 1 · Skills 1 · Templates 1 · Evals 1 · Procedures 1 · Servers 1");
    expect(within(row).getByRole("link", { name: /^servicenow/ })).toHaveAttribute(
      "href",
      "/library/plugins/installed?name=servicenow",
    );
    // What a plugin brought in detail, its servers and gestures are on its page, not in the list.
    expect(screen.queryByTestId("server-servicenow")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Upgrade to/ })).toBeNull();

    expect(screen.getByTestId("trust-northwind")).toHaveTextContent("keyless");
    expect(screen.getByTestId("source-partner")).toHaveTextContent("did not answer");
    const hello = screen.getByTestId("entry-northwind-hello");
    expect(hello).toHaveTextContent("needs core >=0.22.0");
    expect(within(hello).getAllByRole("option").map((o) => o.textContent)).toEqual(["1.0.0"]);
    // Installed already: upgraded or uninstalled above, not installed again.
    const triage = screen.getByTestId("entry-northwind-triage");
    expect(within(triage).queryByRole("button", { name: "Install" })).toBeNull();
    expect(triage).toHaveTextContent("Installed (1.0.0)");
  });

  it("opens an installed plugin's page with its digest, contents and servers", async () => {
    pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("servicenow 0.1.0");
    expect(screen.getByRole("link", { name: "All plugins" })).toHaveAttribute("href", "/library/plugins");
    expect(card).toHaveTextContent("sha256:ab12ab12ab12");
    expect(card).not.toHaveTextContent(DIGEST);
    expect(within(card).getByTestId("contents-templates")).toHaveTextContent("plugin:servicenow/incident-flow");
    expect(within(card).getByTestId("contents-procedures")).toHaveTextContent("connector.mcp.servicenow");
    const server = await within(card).findByTestId("server-servicenow");
    const line = await within(server).findByTestId("instance-servicenow");
    expect(line).toHaveTextContent("unconfigured");
    expect(line).toHaveTextContent("Default");
    expect(within(line).getByRole("link", { name: "Configure" })).toHaveAttribute("href", "/connectors/installed/servicenow?settings=open");
  });

  it("says when the plugin a page names is not installed", async () => {
    pluginPage("ghost");
    expect(await screen.findByText("ghost is not installed in this organisation.")).toBeInTheDocument();
  });

  it("uninstalls the ticked plugins from the table, once confirmed, and names each refusal", async () => {
    api.uninstallPlugin.mockImplementation(async (_org: string, name: string) => {
      if (name === "servicenow") throw new ApiError(409, { title: "a project pins its agent" });
      return { name, version: "1.0.0", removed: { agents: [], skills: [] }, kept: { agents: [], skills: [] } };
    });
    page();
    await screen.findByTestId("installed-servicenow");
    for (const name of ["servicenow", "triage"])
      fireEvent.click(within(screen.getByTestId(`installed-${name}`)).getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Uninstall" }));
    expect(api.uninstallPlugin).not.toHaveBeenCalled();
    expect(await screen.findByText(/Uninstall 2 plugin\(s\): servicenow 0\.1\.0, triage 1\.0\.0\?/)).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Uninstall" });
    fireEvent.click(buttons[buttons.length - 1]!);
    const outcome = await screen.findByTestId("plugins-bulk-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("servicenow: a project pins its agent");
    expect(api.uninstallPlugin).toHaveBeenCalledWith("acme", "triage");
  });

  it("shows the shape of the lists while they are read, then the plugins (OR-1204-13)", async () => {
    let answer: (value: { items: InstalledPlugin[] }) => void = () => undefined;
    api.plugins.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    api.pluginSources.mockReturnValue(new Promise(() => undefined));
    page();
    const skeletons = await screen.findAllByTestId("plugins-skeleton");
    expect(skeletons).toHaveLength(2);
    expect(skeletons[0]).toHaveAttribute("aria-busy", "true");
    expect(skeletons[0]).toHaveAccessibleName(/installed plugins/i);
    answer({ items: [SERVICENOW] });
    expect(await screen.findByTestId("installed-servicenow")).toBeInTheDocument();
    expect(screen.getAllByTestId("plugins-skeleton")).toHaveLength(1);
  });

  it("an install answered 201 says it is installed", async () => {
    api.installPlugin.mockResolvedValue(installed("notes", { version: "0.3.0" }));
    page();
    const notes = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(notes).getByRole("button", { name: "Install" }));
    await waitFor(() => expect(api.installPlugin).toHaveBeenCalledWith("acme", { source: "northwind", name: "notes", version: "0.3.0" }));
    expect(await screen.findByText("notes 0.3.0 is installed.")).toBeInTheDocument();
    expect(screen.queryByTestId("outcome-pending")).toBeNull();
  });

  it("an install answered 202 waits for a second administrator, with the reasons", async () => {
    api.installPlugin.mockResolvedValue({
      status: "pending_approval",
      approval_id: "pa-2",
      reason: "it brings the server `hello`; its skill `greeting` is high risk (script)",
    });
    page();
    const hello = await screen.findByTestId("entry-northwind-hello");
    fireEvent.click(within(hello).getByRole("button", { name: "Install" }));
    const note = await screen.findByTestId("outcome-pending");
    expect(screen.getByText("Waiting for a second administrator", { selector: "p" })).toBeInTheDocument();
    expect(note).toHaveTextContent("Nothing is installed yet: hello 1.0.0");
    expect(note).toHaveTextContent("its skill `greeting` is high risk (script)");
    expect(screen.queryByText(/^hello 1\.0\.0 is installed\./)).toBeNull();
  });

  it("approving shows the API's refusal to the administrator who asked, and installs for another", async () => {
    api.approvePlugin.mockRejectedValueOnce(
      new ApiError(403, { title: "Forbidden", detail: "the administrator who asked cannot approve" }),
    );
    page();
    const row = await screen.findByTestId("approval-pa-1");
    expect(row).toHaveTextContent("You asked for it");
    expect(row).toHaveTextContent("it brings the server `hello`");
    fireEvent.click(within(row).getByRole("button", { name: "Approve and install" }));
    expect(await within(row).findByRole("alert")).toHaveTextContent("the administrator who asked cannot approve");

    api.approvePlugin.mockResolvedValueOnce({ ...WAITING, status: "approved", decided_by: "second@acme.dev" });
    fireEvent.click(within(row).getByRole("button", { name: "Approve and install" }));
    expect(await screen.findByText("hello 1.0.0 is installed.")).toBeInTheDocument();
    expect(api.approvePlugin).toHaveBeenLastCalledWith("acme", "pa-1");
  });

  it("upgrades to the latest version and names what was offered instead of overwritten", async () => {
    api.upgradePlugin.mockResolvedValue({ plugin: { ...TRIAGE, version: "1.2.0", latest: null }, previous_version: "1.0.0", offered: ["triage-lead"] });
    pluginPage("triage");
    const card = await screen.findByTestId("installed-triage");
    fireEvent.click(within(card).getByRole("button", { name: "Upgrade to 1.2.0" }));
    await waitFor(() => expect(api.upgradePlugin).toHaveBeenCalledWith("acme", "triage", { version: "1.2.0" }));
    expect(await screen.findByText(/moved from 1\.0\.0 to 1\.2\.0/)).toHaveTextContent("not overwritten: triage-lead");
  });

  it("an upgrade answered 202 waits too", async () => {
    api.upgradePlugin.mockResolvedValue({ status: "pending_approval", approval_id: "pa-3", reason: "it brings the server `servicenow`" });
    pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    fireEvent.click(within(card).getByRole("button", { name: "Upgrade to 0.2.0" }));
    expect(await screen.findByTestId("outcome-pending")).toHaveTextContent("servicenow 0.2.0 needs another administrator");
  });

  it("uninstalls after a confirmation and shows what was removed and what was kept", async () => {
    api.uninstallPlugin.mockResolvedValue({
      name: "triage",
      version: "1.0.0",
      removed: { agents: ["triage-bot"], skills: [] },
      kept: { agents: ["triage-lead"], skills: ["sizing"] },
    });
    pluginPage("triage");
    const card = await screen.findByTestId("installed-triage");
    fireEvent.click(within(card).getByRole("button", { name: "Uninstall" }));
    expect(api.uninstallPlugin).not.toHaveBeenCalled();
    fireEvent.click(within(within(card).getByTestId("confirmation")).getByRole("button", { name: "Uninstall" }));
    const note = await screen.findByTestId("outcome-uninstalled");
    expect(api.uninstallPlugin).toHaveBeenCalledWith("acme", "triage");
    expect(note).toHaveTextContent("Removed — agents: triage-bot; skills: none.");
    expect(note).toHaveTextContent("Kept as the organisation's own");
    expect(note).toHaveTextContent("agents: triage-lead; skills: sizing.");
  });

  it("a member reads everything, and every gesture is disabled with the reason", async () => {
    session.me = MEMBER;
    page();
    await screen.findByTestId("installed-servicenow");
    await screen.findByTestId("approval-pa-1");
    const reason = screen.getByTestId("plugins-rights");
    expect(reason).toHaveTextContent("Only an organisation administrator");
    const gestures = [
      ...screen.getAllByRole("button", {
        name: /^(Install|Approve and install|Check for updates)$/,
      }),
    ];
    expect(gestures.length).toBeGreaterThanOrEqual(3);
    // The table's Uninstall stays disabled whatever is ticked (ADR 0074).
    fireEvent.click(within(screen.getByTestId("installed-triage")).getByRole("checkbox"));
    expect(screen.getByRole("button", { name: "Uninstall" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Check for updates" })).toBeDisabled();
    for (const button of gestures) {
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute("aria-describedby", "plugins-not-admin");
    }
    expect(api.installPlugin).not.toHaveBeenCalled();
    expect(api.checkPluginUpdates).not.toHaveBeenCalled();
  });

  it("a member reads a plugin's page, and its gestures are disabled with the reason", async () => {
    session.me = MEMBER;
    pluginPage("servicenow");
    await screen.findByTestId("installed-servicenow");
    expect(screen.getByTestId("plugins-rights")).toHaveTextContent("Only an organisation administrator");
    for (const name of ["Upgrade to 0.2.0", "Uninstall"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute("aria-describedby", "plugins-not-admin");
    }
    expect(screen.queryByRole("link", { name: "Configure" })).toBeNull();
    expect(await screen.findByRole("link", { name: "View its connector" })).toBeInTheDocument();
  });
});

describe("checking the sources for new versions", () => {
  it("reads the sources now and offers the upgrade the kept copy did not know", async () => {
    api.plugins.mockResolvedValue({ items: [installed("notes")] });
    api.checkPluginUpdates.mockResolvedValue({ items: [installed("notes", { latest: "1.1.0" })] });
    page();
    const card = await screen.findByTestId("installed-notes");
    expect(within(card).queryByRole("button", { name: /^Upgrade to/ })).toBeNull();
    const sourcesRead = api.pluginSources.mock.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByTestId("outcome-checked")).toHaveTextContent("Available: notes 1.1.0.");
    expect(api.checkPluginUpdates).toHaveBeenCalledWith("acme");
    await waitFor(() => expect(screen.getByTestId("installed-notes")).toHaveTextContent("1.1.0 available"));
    await waitFor(() => expect(api.pluginSources.mock.calls.length).toBeGreaterThan(sourcesRead));
  });

  it("says so when every plugin is at its newest version", async () => {
    api.checkPluginUpdates.mockResolvedValue({ items: [installed("notes")] });
    page();
    await screen.findByTestId("installed-servicenow");
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByTestId("outcome-checked")).toHaveTextContent("Every installed plugin is at the newest");
  });

  it("shows the API's refusal and keeps the list it had", async () => {
    api.checkPluginUpdates.mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "the administrator's" }));
    page();
    await screen.findByTestId("installed-servicenow");
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByText("the administrator's")).toBeInTheDocument();
    expect(screen.getByTestId("installed-servicenow")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check for updates" })).toBeEnabled();
  });
});

describe("an installed plugin's procedures (S84-06, ADR 0215)", () => {
  it("open in the setup panel by their id, with the procedure's own text", async () => {
    window.localStorage.clear();
    pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const open = await within(within(card).getByTestId("contents-procedures")).findByRole("button", {
      name: "connector.mcp.servicenow",
    });
    expect(api.getProcedure).toHaveBeenCalledWith("connector.mcp.servicenow");
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    fireEvent.click(open);
    const panel = screen.getByTestId("procedure-panel");
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveTextContent("Connect a ServiceNow instance");
    expect(within(panel).getByTestId("procedure-section-at")).toHaveTextContent("The integration user");
  });

  it("an id the API does not serve stays plain text", async () => {
    api.getProcedure.mockRejectedValue(new ApiError(404, { title: "Not found" }));
    pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const line = within(card).getByTestId("contents-procedures");
    await waitFor(() => expect(api.getProcedure).toHaveBeenCalled());
    expect(line).toHaveTextContent("connector.mcp.servicenow");
    expect(within(line).queryByRole("button")).toBeNull();
  });
});

describe("profiles, servers and instances (S86-05, ADR 0224)", () => {
  const ARCHIVE = instance("servicenow-archive", { state: "failing", status: "error", last_error: "connection refused" });
  const READY = instance("servicenow-eu", { state: "ready", status: "ok" });

  it("shows a plugin's profiles and what each server implements, with every instance and its state", async () => {
    api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE, READY, ARCHIVE] });
    pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const profile = within(card).getByTestId("profile-servicenow/itsm@1");
    expect(within(profile).getByRole("link", { name: "servicenow/itsm@1" })).toHaveAttribute(
      "href",
      "/library/plugins/profile?name=servicenow%2Fitsm%401",
    );
    const server = await within(card).findByTestId("server-servicenow");
    expect(within(server).getByTestId("implements-servicenow")).toHaveTextContent("servicenow/itsm@1");
    expect(await within(server).findByTestId("instance-servicenow-eu")).toHaveTextContent("ready");
    expect(within(server).getByTestId("instance-servicenow-archive")).toHaveTextContent("failing");
    expect(within(server).getByTestId("instance-servicenow-archive")).toHaveTextContent("connection refused");
    expect(within(server).getByTestId("instance-servicenow")).toHaveTextContent("unconfigured");
    expect(api.pluginServerInstances).toHaveBeenCalledWith("acme", "servicenow", "servicenow");
  });

  it("deletes a named instance after a confirmation, and offers no delete on the default one", async () => {
    api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE, READY] });
    api.deletePluginServerInstance.mockResolvedValue(undefined);
    pluginPage("servicenow");
    const server = await within(await screen.findByTestId("installed-servicenow")).findByTestId("server-servicenow");
    const named = await within(server).findByTestId("instance-servicenow-eu");
    expect(within(within(server).getByTestId("instance-servicenow")).queryByRole("button", { name: "Delete" })).toBeNull();
    fireEvent.click(within(named).getByRole("button", { name: "Delete" }));
    expect(api.deletePluginServerInstance).not.toHaveBeenCalled(); // asked first
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(api.deletePluginServerInstance).toHaveBeenCalledWith("acme", "servicenow", "servicenow", "servicenow-eu"),
    );
  });

  it("adds an instance by its name, then lands on that instance's connector page", async () => {
    api.createPluginServerInstance.mockResolvedValue(instance("servicenow-eu"));
    pluginPage("servicenow");
    const server = await within(await screen.findByTestId("installed-servicenow")).findByTestId("server-servicenow");
    fireEvent.click(await within(server).findByRole("button", { name: "Add instance" }));
    const add = within(server).getByRole("button", { name: "Add and configure" });
    expect(add).toBeDisabled(); // no name yet
    const field = within(server).getByLabelText(/Name of the new instance/);
    fireEvent.change(field, { target: { value: "Bad Name" } });
    expect(add).toBeDisabled();
    expect(server).toHaveTextContent("This name is not valid.");
    fireEvent.change(field, { target: { value: "servicenow" } });
    expect(add).toBeDisabled(); // the default instance already has it
    expect(server).toHaveTextContent("This instance already exists.");
    fireEvent.change(field, { target: { value: "servicenow-eu" } });
    fireEvent.click(add);
    await waitFor(() =>
      expect(api.createPluginServerInstance).toHaveBeenCalledWith("acme", "servicenow", "servicenow", { name: "servicenow-eu" }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/connectors/installed/servicenow-eu?settings=open"));
  });

  it("says why the API refused a name and stays on the page", async () => {
    api.createPluginServerInstance.mockRejectedValue(new ApiError(409, { title: "the organisation already has a connector `crm`" }));
    pluginPage("servicenow");
    const server = await within(await screen.findByTestId("installed-servicenow")).findByTestId("server-servicenow");
    fireEvent.click(await within(server).findByRole("button", { name: "Add instance" }));
    fireEvent.change(within(server).getByLabelText(/Name of the new instance/), { target: { value: "crm" } });
    fireEvent.click(within(server).getByRole("button", { name: "Add and configure" }));
    expect(await within(server).findByText(/already has a connector/)).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("a member reads the instances but has neither Add instance nor Delete", async () => {
    session.me = MEMBER;
    api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE, READY] });
    pluginPage("servicenow");
    const server = await within(await screen.findByTestId("installed-servicenow")).findByTestId("server-servicenow");
    await within(server).findByTestId("instance-servicenow-eu");
    expect(within(server).getByRole("button", { name: "Add instance" })).toBeDisabled();
    expect(within(server).getByRole("button", { name: "Delete" })).toBeDisabled();
    expect(within(server).getAllByRole("link", { name: "View its connector" })).toHaveLength(2);
  });
});
