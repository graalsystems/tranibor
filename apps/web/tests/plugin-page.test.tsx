import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PluginPage from "@/app/library/plugins/[name]/page";
import InstalledPluginAlias from "@/app/library/plugins/installed/page";
import { ApiError } from "@/lib/api";
import { reasonText } from "@/lib/plugins";
import type { McpRequest, MeDto, PluginApproval } from "@/lib/types";
import { proceduresApi } from "@/mocks/procedures";
import {
  ADMIN,
  DEFAULT_INSTANCE,
  DIGEST,
  installed,
  instance,
  MEMBER,
  PROFILE,
  SERVICENOW,
  SOURCES,
  TRIAGE,
  WAITING,
} from "./plugins-fixtures";

/**
 * OR-1209-plugins: a plugin's own page, installed or not (rule A, ADR 0265). Install answers 201 or 202 (a
 * second administrator), the approval the API refuses to the one who asked shows its error, upgrade and
 * uninstall say what they did (the kept list), a server says its connector's state with a link to configure
 * it, and a member reads without a gesture.
 */
const { api, session, push, search } = vi.hoisted(() => ({
  api: {
    plugins: vi.fn(),
    pluginSources: vi.fn(),
    pluginApprovals: vi.fn(),
    pluginProfiles: vi.fn(),
    pluginServerInstances: vi.fn(),
    createPluginServerInstance: vi.fn(),
    allProjects: vi.fn(),
    orgConnector: vi.fn(),
    deletePluginServerInstance: vi.fn(),
    installPlugin: vi.fn(),
    upgradePlugin: vi.fn(),
    uninstallPlugin: vi.fn(),
    approvePlugin: vi.fn(),
    getProcedure: vi.fn(),
    mcpRequests: vi.fn(),
    requestMcpServer: vi.fn(),
    refuseMcpRequest: vi.fn(),
  },
  session: { me: null as MeDto | null },
  push: vi.fn(),
  search: { value: "" },
}));

import { pick } from "./pick";
vi.mock("next/navigation", () => ({
  usePathname: () => "/library/plugins",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(search.value),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: session.me }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

const EARLIER: PluginApproval = {
  ...WAITING,
  id: "pa-0",
  status: "approved",
  decided_by: "second@acme.dev",
};

const asks = (items: McpRequest[], canDecide: boolean) => ({
  items,
  meta: { has_more: false, next_cursor: null },
  can_decide: canDecide,
});
const ASKED: McpRequest = {
  id: "mr-9",
  plugin: "hello",
  title: "hello",
  status: "requested",
  reason: "to greet",
  requested_by: "marc@acme.dev",
  requested_at: "2026-12-24T09:00:00Z",
};

beforeEach(() => {
  search.value = "";
  for (const fn of Object.values(api)) fn.mockReset();
  session.me = ADMIN;
  api.plugins.mockResolvedValue({ items: [SERVICENOW, TRIAGE] });
  api.pluginSources.mockResolvedValue({ sources: SOURCES });
  api.pluginApprovals.mockResolvedValue({ items: [WAITING, EARLIER] });
  api.pluginProfiles.mockResolvedValue({ items: [PROFILE] });
  api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE] });
  api.mcpRequests.mockResolvedValue(asks([], true));
  push.mockReset();
  api.getProcedure.mockImplementation(async (id: string) =>
    proceduresApi("GET", `/procedures/${id}`),
  );
});

const client = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false } } });

/** A plugin's own page, at `/library/plugins/<name>`. */
async function pluginPage(name: string) {
  await act(async () => {
    render(
      <QueryClientProvider client={client()}>
        <Suspense fallback="…">
          <PluginPage params={Promise.resolve({ name })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

describe("a plugin's page", () => {
  it("opens an installed plugin with its digest, contents and servers", async () => {
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "servicenow 0.1.0",
    );
    expect(screen.getByRole("link", { name: "All plugins" })).toHaveAttribute(
      "href",
      "/library/plugins",
    );
    expect(screen.getByTestId("plugin-status")).toHaveTextContent(
      "0.2.0 available",
    );
    expect(screen.getByTestId("plugin-status")).toHaveTextContent("Default");
    expect(card).toHaveTextContent("sha256:ab12ab12ab12");
    expect(card).not.toHaveTextContent(DIGEST);
    expect(within(card).getByTestId("contents-templates")).toHaveTextContent(
      "plugin:servicenow/incident-flow",
    );
    expect(within(card).getByTestId("contents-procedures")).toHaveTextContent(
      "connector.mcp.servicenow",
    );
    const server = await within(card).findByTestId("server-servicenow");
    const line = await within(server).findByTestId("instance-servicenow");
    expect(line).toHaveTextContent("unconfigured");
    expect(line).toHaveTextContent("Default");
    expect(
      within(line).getByRole("link", { name: "Configure" }),
    ).toHaveAttribute("href", "/connectors/installed/servicenow?settings=open");
  });

  it("draws the page of a plugin stored without `apps`, and lists the apps of one that has some", async () => {
    // Rows installed before apps have no `apps` key (S112-21).
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    expect(within(card).getByTestId("contents-templates")).toBeInTheDocument();
    expect(within(card).queryByTestId("contents-apps")).toBeNull();
  });

  it("lists the apps a plugin ships", async () => {
    api.plugins.mockResolvedValue({
      items: [
        { ...SERVICENOW, contents: { ...SERVICENOW.contents, apps: ["field-desk"] } },
      ],
    });
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    expect(within(card).getByTestId("contents-apps")).toHaveTextContent(
      "Apps: field-desk",
    );
  });

  it("says in the reader's language why a page of an app waits", () => {
    expect(
      reasonText({ kind: "app_page", name: "field-desk", detail: "apps/x.html" }),
    ).toBe("its app field-desk ships a page of its own (apps/x.html)");
  });

  it("says what each source offers of an installed plugin, with no second install", async () => {
    await pluginPage("triage");
    const offer = await screen.findByTestId("entry-northwind-triage");
    expect(
      screen.getByRole("heading", { level: 2, name: "Versions offered" }),
    ).toBeInTheDocument();
    expect(offer).toHaveTextContent("1.2.0");
    expect(offer).toHaveTextContent("Installed (1.0.0).");
    expect(within(offer).queryByRole("button", { name: "Install" })).toBeNull();
    expect(within(offer).getByTestId("trust-northwind")).toHaveTextContent(
      "keyless",
    );
  });

  it("says when the plugin a page names is neither installed nor offered", async () => {
    await pluginPage("ghost");
    expect(
      await screen.findByText(
        "ghost is neither installed in this organisation nor offered by a source.",
      ),
    ).toBeInTheDocument();
  });

  it("says no source offers an installed plugin the sources do not list", async () => {
    await pluginPage("servicenow");
    await screen.findByTestId("installed-servicenow");
    expect(await screen.findByText("No source offers it.")).toBeInTheDocument();
  });

  it("an offered plugin that is not installed shows the version to install, and the versions this core refuses", async () => {
    await pluginPage("notes");
    const offer = await screen.findByTestId("entry-northwind-notes");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      /^notes$/,
    );
    expect(
      screen.getByRole("heading", { level: 2, name: "Install" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("plugin-status")).toHaveTextContent(
      "Not installed",
    );
    expect(
      within(offer)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["0.3.0"]);
  });

  it("strikes through a version this core does not admit", async () => {
    await pluginPage("hello");
    const offer = await screen.findByTestId("entry-northwind-hello");
    expect(offer).toHaveTextContent("needs core >=0.22.0");
    expect(
      within(offer)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["1.0.0"]);
  });

  it("an install answered 201 says it is installed", async () => {
    api.installPlugin.mockResolvedValue(
      installed("notes", { version: "0.3.0" }),
    );
    await pluginPage("notes");
    const notes = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(notes).getByRole("button", { name: "Install" }));
    await waitFor(() =>
      expect(api.installPlugin).toHaveBeenCalledWith("acme", {
        source: "northwind",
        name: "notes",
        version: "0.3.0",
      }),
    );
    expect(
      await screen.findByText("notes 0.3.0 is installed."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("outcome-pending")).toBeNull();
  });

  it("an install answered 202 waits for a second administrator, with the reasons", async () => {
    api.installPlugin.mockResolvedValue({
      status: "pending_approval",
      approval_id: "pa-2",
      reason:
        "it brings the server `notes`; its skill `greeting` is high risk (script)",
    });
    await pluginPage("notes");
    const notes = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(notes).getByRole("button", { name: "Install" }));
    const note = await screen.findByTestId("outcome-pending");
    expect(
      screen.getByText("Waiting for a second administrator", { selector: "p" }),
    ).toBeInTheDocument();
    expect(note).toHaveTextContent("Nothing is installed yet: notes 0.3.0");
    expect(note).toHaveTextContent(
      "its skill `greeting` is high risk (script)",
    );
    expect(screen.queryByText(/^notes 0\.3\.0 is installed\./)).toBeNull();
  });

  it("shows the request that waits, and the history of those decided", async () => {
    await pluginPage("hello");
    const row = await screen.findByTestId("approval-pa-1");
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Waiting for a second administrator (1)",
      }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("plugin-status")).toHaveTextContent(
      "Waiting for approval",
    );
    expect(row).toHaveTextContent(
      "You asked for it: another administrator approves it.",
    );
    const history = screen.getByTestId("approvals-decided");
    expect(history).toHaveTextContent(
      "1.0.0 — install, approved by second@acme.dev",
    );
  });

  it("a deployment without a second approval tells the one who asked that they approve it themselves (ADR 0322)", async () => {
    api.pluginApprovals.mockResolvedValue({
      items: [WAITING, EARLIER],
      approve_own: "deployment",
    });
    await pluginPage("hello");
    const row = await screen.findByTestId("approval-pa-1");
    expect(
      screen.getByRole("heading", { level: 2, name: "Waiting for approval (1)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/This deployment does not require a second administrator/),
    ).toBeInTheDocument();
    expect(row).toHaveTextContent(
      "You asked for it, and you may approve it yourself: this deployment does not require a second administrator.",
    );
    expect(row).not.toHaveTextContent("another administrator approves it");
  });

  it("the organisation's only administrator is told they approve their own request", async () => {
    api.pluginApprovals.mockResolvedValue({
      items: [WAITING, EARLIER],
      approve_own: "sole_admin",
    });
    await pluginPage("hello");
    const row = await screen.findByTestId("approval-pa-1");
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Waiting for a second administrator (1)",
      }),
    ).toBeInTheDocument();
    expect(row).toHaveTextContent(
      "you are the organisation's only administrator.",
    );
  });

  it("approving shows the API's refusal to the administrator who asked, and installs for another", async () => {
    api.approvePlugin.mockRejectedValueOnce(
      new ApiError(403, {
        title: "Forbidden",
        detail: "the administrator who asked cannot approve",
      }),
    );
    await pluginPage("hello");
    const row = await screen.findByTestId("approval-pa-1");
    expect(row).toHaveTextContent("it brings the server `hello`");
    fireEvent.click(
      within(row).getByRole("button", { name: "Approve and install" }),
    );
    expect(await within(row).findByRole("alert")).toHaveTextContent(
      "the administrator who asked cannot approve",
    );

    api.approvePlugin.mockResolvedValueOnce({
      ...WAITING,
      status: "approved",
      decided_by: "second@acme.dev",
    });
    fireEvent.click(
      within(row).getByRole("button", { name: "Approve and install" }),
    );
    expect(
      await screen.findByText("hello 1.0.0 is installed."),
    ).toBeInTheDocument();
    expect(api.approvePlugin).toHaveBeenLastCalledWith("acme", "pa-1");
  });

  it("upgrades to the latest version and names what was offered instead of overwritten", async () => {
    api.upgradePlugin.mockResolvedValue({
      plugin: { ...TRIAGE, version: "1.2.0", latest: null },
      previous_version: "1.0.0",
      offered: ["triage-lead"],
      held: [{ agent: "triage-helper", version: 4, reason: "78% of cases pass" }],
    });
    await pluginPage("triage");
    const card = await screen.findByTestId("installed-triage");
    fireEvent.click(
      within(card).getByRole("button", { name: "Upgrade to 1.2.0" }),
    );
    await waitFor(() =>
      expect(api.upgradePlugin).toHaveBeenCalledWith("acme", "triage", {
        version: "1.2.0",
      }),
    );
    expect(
      await screen.findByText(/moved from 1\.0\.0 to 1\.2\.0/),
    ).toHaveTextContent("not overwritten: triage-lead");
    const held = screen.getByTestId("plugins-held");
    expect(held).toHaveTextContent("Not in production (1)");
    expect(held).toHaveTextContent("triage-helper: version 4 is saved");
    expect(held).toHaveTextContent("78% of cases pass");
  });

  it("an upgrade answered 202 waits too", async () => {
    api.upgradePlugin.mockResolvedValue({
      status: "pending_approval",
      approval_id: "pa-3",
      reason: "it brings the server `servicenow`",
    });
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    fireEvent.click(
      within(card).getByRole("button", { name: "Upgrade to 0.2.0" }),
    );
    expect(await screen.findByTestId("outcome-pending")).toHaveTextContent(
      "servicenow 0.2.0 needs another administrator",
    );
  });

  it("uninstalls after a confirmation and shows what was removed and what was kept", async () => {
    api.uninstallPlugin.mockResolvedValue({
      name: "triage",
      version: "1.0.0",
      removed: { agents: ["triage-bot"], skills: [] },
      kept: { agents: ["triage-lead"], skills: ["sizing"] },
    });
    await pluginPage("triage");
    const card = await screen.findByTestId("installed-triage");
    fireEvent.click(within(card).getByRole("button", { name: "Uninstall" }));
    expect(api.uninstallPlugin).not.toHaveBeenCalled();
    fireEvent.click(
      within(within(card).getByTestId("confirmation")).getByRole("button", {
        name: "Uninstall",
      }),
    );
    const note = await screen.findByTestId("outcome-uninstalled");
    expect(api.uninstallPlugin).toHaveBeenCalledWith("acme", "triage");
    expect(note).toHaveTextContent(
      "Removed — agents: triage-bot; skills: none.",
    );
    expect(note).toHaveTextContent("Kept as the organisation's own");
    expect(note).toHaveTextContent("agents: triage-lead; skills: sizing.");
  });

  it("a member reads a plugin's page, and its gestures are disabled with the reason", async () => {
    session.me = MEMBER;
    await pluginPage("servicenow");
    await screen.findByTestId("installed-servicenow");
    expect(screen.getByTestId("plugins-rights")).toHaveTextContent(
      "Only an organisation administrator",
    );
    for (const name of ["Upgrade to 0.2.0", "Uninstall"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute("aria-describedby", "plugins-not-admin");
    }
    expect(screen.queryByRole("link", { name: "Configure" })).toBeNull();
    expect(
      await screen.findByRole("link", { name: "View its connector" }),
    ).toBeInTheDocument();
  });
});

describe("asking for a plugin that is not installed (S100-12, ADR 0267)", () => {
  it("a member asks an administrator, with a reason, then reads that it waits", async () => {
    session.me = MEMBER;
    api.mcpRequests.mockResolvedValue(asks([], false));
    api.requestMcpServer.mockResolvedValue(ASKED);
    await pluginPage("hello");
    fireEvent.click(
      await screen.findByRole("button", { name: "Ask an administrator for it" }),
    );
    fireEvent.change(screen.getByLabelText("Why you need it (optional)"), {
      target: { value: "to greet" },
    });
    api.mcpRequests.mockResolvedValue(asks([ASKED], false));
    fireEvent.click(screen.getByRole("button", { name: "Send the request" }));
    await screen.findByTestId("request-sent");
    expect(api.requestMcpServer).toHaveBeenCalledWith("acme", {
      plugin: "hello",
      reason: "to greet",
    });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(await screen.findByTestId("plugin-request")).toHaveTextContent(
      "Your request: Waiting",
    );
    expect(
      screen.queryByRole("button", { name: "Ask an administrator for it" }),
    ).toBeNull();
  });

  it("a member who was refused reads why and may ask again", async () => {
    session.me = MEMBER;
    api.mcpRequests.mockResolvedValue(
      asks([{ ...ASKED, status: "refused", decision_note: "later" }], false),
    );
    await pluginPage("hello");
    expect(await screen.findByTestId("plugin-request")).toHaveTextContent(
      "Refused: later",
    );
    expect(
      screen.getByRole("button", { name: "Ask an administrator for it" }),
    ).toBeEnabled();
  });

  it("an administrator sees who asked and why, and may refuse", async () => {
    api.mcpRequests.mockResolvedValue(asks([ASKED], true));
    api.refuseMcpRequest.mockResolvedValue({});
    await pluginPage("hello");
    const asked = await screen.findByTestId("plugin-request");
    expect(asked).toHaveTextContent("asked by marc@acme.dev");
    expect(asked).toHaveTextContent("to greet");
    fireEvent.click(within(asked).getByRole("button", { name: "Refuse" }));
    await waitFor(() =>
      expect(api.refuseMcpRequest).toHaveBeenCalledWith("acme", "mr-9"),
    );
  });

  it("an installed plugin is not asked for", async () => {
    session.me = MEMBER;
    api.mcpRequests.mockResolvedValue(asks([], false));
    await pluginPage("servicenow");
    await screen.findByTestId("installed-servicenow");
    expect(screen.queryByTestId("plugin-request")).toBeNull();
  });
});

describe("an installed plugin's procedures (S84-06, ADR 0215)", () => {
  it("open in the setup panel by their id, with the procedure's own text", async () => {
    window.localStorage.clear();
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const open = await within(
      within(card).getByTestId("contents-procedures"),
    ).findByRole("button", {
      name: "connector.mcp.servicenow",
    });
    expect(api.getProcedure).toHaveBeenCalledWith("connector.mcp.servicenow");
    expect(screen.queryByTestId("procedure-panel")).toBeNull();
    fireEvent.click(open);
    const panel = screen.getByTestId("procedure-panel");
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveTextContent(
      "Connect a ServiceNow instance",
    );
    expect(within(panel).getByTestId("procedure-section-at")).toHaveTextContent(
      "The integration user",
    );
  });

  it("an id the API does not serve stays plain text", async () => {
    api.getProcedure.mockRejectedValue(
      new ApiError(404, { title: "Not found" }),
    );
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const line = within(card).getByTestId("contents-procedures");
    await waitFor(() => expect(api.getProcedure).toHaveBeenCalled());
    expect(line).toHaveTextContent("connector.mcp.servicenow");
    expect(within(line).queryByRole("button")).toBeNull();
  });
});

describe("profiles, servers and instances (S86-05, ADR 0224)", () => {
  const ARCHIVE = instance("servicenow-archive", {
    state: "failing",
    status: "error",
    last_error: "connection refused",
  });
  const READY = instance("servicenow-eu", { state: "ready", status: "ok" });

  it("shows a plugin's profiles and what each server implements, with every instance and its state", async () => {
    api.pluginServerInstances.mockResolvedValue({
      items: [DEFAULT_INSTANCE, READY, ARCHIVE],
    });
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    const profile = within(card).getByTestId("profile-servicenow/itsm@1");
    expect(
      within(profile).getByRole("link", { name: "servicenow/itsm@1" }),
    ).toHaveAttribute(
      "href",
      "/library/plugins/profile?name=servicenow%2Fitsm%401",
    );
    const server = await within(card).findByTestId("server-servicenow");
    expect(
      within(server).getByTestId("implements-servicenow"),
    ).toHaveTextContent("servicenow/itsm@1");
    expect(
      await within(server).findByTestId("instance-servicenow-eu"),
    ).toHaveTextContent("ready");
    expect(
      within(server).getByTestId("instance-servicenow-archive"),
    ).toHaveTextContent("failing");
    expect(
      within(server).getByTestId("instance-servicenow-archive"),
    ).toHaveTextContent("connection refused");
    expect(within(server).getByTestId("instance-servicenow")).toHaveTextContent(
      "unconfigured",
    );
    expect(api.pluginServerInstances).toHaveBeenCalledWith(
      "acme",
      "servicenow",
      "servicenow",
    );
  });

  it("deletes a named instance after a confirmation, and offers no delete on the default one", async () => {
    api.pluginServerInstances.mockResolvedValue({
      items: [DEFAULT_INSTANCE, READY],
    });
    api.deletePluginServerInstance.mockResolvedValue(undefined);
    await pluginPage("servicenow");
    const server = await within(
      await screen.findByTestId("installed-servicenow"),
    ).findByTestId("server-servicenow");
    const named = await within(server).findByTestId("instance-servicenow-eu");
    expect(
      within(within(server).getByTestId("instance-servicenow")).queryByRole(
        "button",
        { name: "Delete" },
      ),
    ).toBeNull();
    fireEvent.click(within(named).getByRole("button", { name: "Delete" }));
    expect(api.deletePluginServerInstance).not.toHaveBeenCalled(); // asked first
    fireEvent.click(
      within(screen.getByTestId("confirmation")).getByRole("button", {
        name: "Delete",
      }),
    );
    await waitFor(() =>
      expect(api.deletePluginServerInstance).toHaveBeenCalledWith(
        "acme",
        "servicenow",
        "servicenow",
        "servicenow-eu",
      ),
    );
  });

  it("says which project falls back before a reserved instance is deleted (ADR 0393)", async () => {
    api.pluginServerInstances.mockResolvedValue({
      items: [DEFAULT_INSTANCE, READY],
    });
    api.orgConnector.mockResolvedValue({
      exclusive_project: "acme:hr",
      serves_as: "mailbox",
    });
    await pluginPage("servicenow");
    const named = await screen.findByTestId("instance-servicenow-eu");
    fireEvent.click(within(named).getByRole("button", { name: "Delete" }));
    expect(await screen.findByTestId("reserved-removal")).toHaveTextContent(
      "It is reserved to the project acme:hr, which calls it mailbox. Once it is deleted, that project reaches the organisation's connector named mailbox, if there is one.",
    );
  });

  it("adds an instance by its name, then lands on that instance's connector page", async () => {
    api.createPluginServerInstance.mockResolvedValue(instance("servicenow-eu"));
    await pluginPage("servicenow");
    const server = await within(
      await screen.findByTestId("installed-servicenow"),
    ).findByTestId("server-servicenow");
    fireEvent.click(
      await within(server).findByRole("button", { name: "Add instance" }),
    );
    const add = within(server).getByRole("button", {
      name: "Add and configure",
    });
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
      expect(api.createPluginServerInstance).toHaveBeenCalledWith(
        "acme",
        "servicenow",
        "servicenow",
        { name: "servicenow-eu" },
      ),
    );
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith(
        "/connectors/installed/servicenow-eu?settings=open",
      ),
    );
  });

  it("reserves a new instance to a project, under the name its workflows use (ADR 0393)", async () => {
    api.createPluginServerInstance.mockResolvedValue(instance("servicenow-hr"));
    api.allProjects.mockResolvedValue([
      { id: "acme:hr", slug: "hr", name: "HR" },
    ]);
    await pluginPage("servicenow");
    const server = await within(
      await screen.findByTestId("installed-servicenow"),
    ).findByTestId("server-servicenow");
    fireEvent.click(
      await within(server).findByRole("button", { name: "Add instance" }),
    );
    fireEvent.change(within(server).getByLabelText(/Name of the new instance/), {
      target: { value: "servicenow-hr" },
    });
    await pick(
      within(server).getByRole("combobox", { name: "Reserve to a project" }),
      "hr",
    );
    fireEvent.change(within(server).getByLabelText(/Name its workflows use/), {
      target: { value: "mailbox" },
    });
    fireEvent.click(
      within(server).getByRole("button", { name: "Add and configure" }),
    );
    await waitFor(() =>
      expect(api.createPluginServerInstance).toHaveBeenCalledWith(
        "acme",
        "servicenow",
        "servicenow",
        {
          name: "servicenow-hr",
          exclusive_project: "acme:hr",
          serves_as: "mailbox",
        },
      ),
    );
  });

  it("says why the API refused a name and stays on the page", async () => {
    api.createPluginServerInstance.mockRejectedValue(
      new ApiError(409, {
        title: "the organisation already has a connector `crm`",
      }),
    );
    await pluginPage("servicenow");
    const server = await within(
      await screen.findByTestId("installed-servicenow"),
    ).findByTestId("server-servicenow");
    fireEvent.click(
      await within(server).findByRole("button", { name: "Add instance" }),
    );
    fireEvent.change(
      within(server).getByLabelText(/Name of the new instance/),
      { target: { value: "crm" } },
    );
    fireEvent.click(
      within(server).getByRole("button", { name: "Add and configure" }),
    );
    expect(
      await within(server).findByText(/already has a connector/),
    ).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("a member reads the instances but has neither Add instance nor Delete", async () => {
    session.me = MEMBER;
    api.pluginServerInstances.mockResolvedValue({
      items: [DEFAULT_INSTANCE, READY],
    });
    await pluginPage("servicenow");
    const server = await within(
      await screen.findByTestId("installed-servicenow"),
    ).findByTestId("server-servicenow");
    await within(server).findByTestId("instance-servicenow-eu");
    expect(
      within(server).getByRole("button", { name: "Add instance" }),
    ).toBeDisabled();
    expect(
      within(server).getByRole("button", { name: "Delete" }),
    ).toBeDisabled();
    expect(
      within(server).getAllByRole("link", { name: "View its connector" }),
    ).toHaveLength(2);
  });
});

describe("the former address of a plugin's page", () => {
  it("/library/plugins/installed?name= shows the same page, and serves a plugin named like a static segment", async () => {
    search.value = "name=servicenow";
    await act(async () => {
      render(
        <QueryClientProvider client={client()}>
          <InstalledPluginAlias />
        </QueryClientProvider>,
      );
    });
    expect(
      await screen.findByTestId("installed-servicenow"),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "servicenow 0.1.0",
    );
  });
});
