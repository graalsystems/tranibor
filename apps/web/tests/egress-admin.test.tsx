import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EgressRulePage from "@/app/admin/egress/[id]/page";
import NewEgressRulePage from "@/app/admin/egress/new/page";
import NetworkActivityPage from "@/app/admin/egress/activity/page";
import EgressPage from "@/app/admin/egress/page";
import NetworkSettingsPage from "@/app/admin/egress/settings/page";
import { api } from "@/lib/api";
import type { EgressOverview } from "@/lib/types";

const nav = vi.hoisted(() => ({ push: vi.fn(), query: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push, replace: vi.fn() }),
  usePathname: () => "/admin/egress",
  useSearchParams: () => new URLSearchParams(nav.query),
}));
const memberships = vi.hoisted(() => ({ list: [] as { org: string; role: string; project_slug: string | null }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { memberships: memberships.list } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgEgress: vi.fn(),
      revokeOrgEgressRule: vi.fn().mockResolvedValue({}),
      createOrgEgressRule: vi.fn().mockResolvedValue({}),
      requestOrgEgress: vi.fn().mockResolvedValue({}),
      updateOrgEgressRule: vi.fn().mockResolvedValue({}),
      refuseOrgEgressRequest: vi.fn().mockResolvedValue({}),
      approveOrgEgressRequest: vi.fn().mockResolvedValue({}),
      checkOrgEgress: vi.fn(),
      policyCeiling: vi.fn().mockResolvedValue({}),
      outboundProxy: vi.fn().mockResolvedValue({ proxy: null }),
      networkActivity: vi.fn().mockResolvedValue({ rows: [] }),
      mcpGateway: vi.fn(),
    },
  };
});

const overview = (canDecide: boolean): EgressOverview => ({
  mode: "enforce",
  ceiling: { api: ["api.github.com"], workers: [] },
  rules: [
    { id: "r1", host: "api.github.com", ports: [443], used_by: ["api"], status: "allowed", origin: "migration", decided_by: "platform" },
    { id: "r2", host: "mcp.example.test", ports: [443], used_by: ["api"], status: "allowed", origin: "org-connector:vendor", decided_by: "augustin@acme.dev" },
  ],
  requests: [{ id: "q1", host: "docs.example.test", ports: [443], used_by: ["api", "workers"], status: "requested", reason: "the docs site", origin: "knowledge-source:docs", requested_by: "lea@acme.dev" }],
  can_decide: canDecide,
});

function view(page: React.ReactNode = <EgressPage />) {
  return act(async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense fallback={null}>{page}</Suspense>
      </QueryClientProvider>,
    );
    await Promise.resolve();
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  memberships.list = [];
  nav.query = "";
});

describe("/admin/egress (S39-22)", () => {
  it("shows the mode, the ceiling per family, the rules and the requests", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view();
    expect((await screen.findByTestId("egress-deployment")).textContent).toContain("enforce");
    expect(screen.getByTestId("ceiling-api").textContent).toBe("api.github.com");
    expect(screen.getByTestId("ceiling-workers").textContent).toBe("not declared");
    const origin = within(screen.getByTestId("egress-rules")).getByRole("link", { name: "Connector vendor" });
    expect(origin).toHaveAttribute("href", "/connectors/installed/vendor");
    expect(origin).toHaveAttribute("title", "org-connector:vendor");
    expect(screen.getByTestId("egress-pending").textContent).toContain("docs.example.test");
  });

  it("lists what the platform must still open, and shows the change on demand", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    vi.mocked(api.checkOrgEgress).mockResolvedValue({
      ok: false,
      verdicts: [
        {
          host: "mcp.example.test",
          port: 443,
          used_by: "api",
          org: "allowed",
          ceiling: "outside",
          can_allow: true,
          platform_change: { needed: true, snippet: "add mcp.example.test\n", owner: "the platform team" },
        },
      ],
    });
    await view();
    const list = await screen.findByTestId("egress-platform-list");
    expect(list.textContent).toContain("mcp.example.test");
    expect(list.textContent).not.toContain("api.github.com");
    fireEvent.click(screen.getByRole("button", { name: "Show the change" }));
    expect(await screen.findByTestId("egress-snippet")).toHaveTextContent("add mcp.example.test");
    expect(api.checkOrgEgress).toHaveBeenCalledWith("acme", expect.objectContaining({ targets: [{ host: "mcp.example.test", port: 443, used_by: ["api"] }] }));
  });

  it("says what uses each host, which ones have no known use, and what a revocation stops", async () => {
    const used = overview(true);
    const names = ["Jira", "Wiki", "CRM"];
    used.rules[0] = { ...used.rules[0]!, uses: names.map((name) => ({ kind: "connector" as const, name, ref: name.toLowerCase() })) };
    const ago = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();
    used.rules[0]!.last_called_at = ago(2);
    used.rules[1] = { ...used.rules[1]!, uses: [], unused: true, calls_recorded_since: ago(72) };
    vi.mocked(api.orgEgress).mockResolvedValue(used);
    await view();
    const table = await screen.findByTestId("egress-rules");
    expect(within(table).getByText(/Used by/)).toBeInTheDocument();
    expect(screen.getByText("2 hours ago")).toBeInTheDocument();
    expect(screen.getByText("None recorded; counting began 3 days ago")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "Jira" })).toHaveAttribute("href", "/connectors/installed/jira");
    expect(table).toHaveTextContent("Jira, Wiki and 1 more");
    expect(table).toHaveTextContent("No known use · Connector vendor");
    expect(screen.getByText(/2 allowed · 1 with no known use/)).toBeInTheDocument();
    for (const box of within(table).getAllByRole("checkbox", { name: "Select this row" })) fireEvent.click(box);
    fireEvent.click(within(table).getByRole("button", { name: "Revoke" }));
    expect(await screen.findByTestId("confirmation")).toHaveTextContent("What uses it today stops working: Jira, Wiki, CRM.");
  });

  it("an administrator revokes ticked hosts after a confirmation, and approves a request", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view();
    const table = await screen.findByTestId("egress-rules");
    const boxes = within(table).getAllByRole("checkbox", { name: "Select this row" });
    fireEvent.click(boxes[0]!);
    fireEvent.click(boxes[1]!);
    fireEvent.click(within(table).getByRole("button", { name: "Revoke" }));
    const confirmation = await screen.findByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Revoke these 2 hosts?");
    expect(api.revokeOrgEgressRule).not.toHaveBeenCalled();
    fireEvent.click(within(confirmation).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(api.revokeOrgEgressRule).toHaveBeenCalledTimes(2));
    expect(api.revokeOrgEgressRule).toHaveBeenCalledWith("acme", "r1");
    expect(api.revokeOrgEgressRule).toHaveBeenCalledWith("acme", "r2");
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.approveOrgEgressRequest).toHaveBeenCalledWith("acme", "q1", { ports: [443], used_by: ["api", "workers"] }));
  });

  it("says what an approval opens before the button, and shows the request again when it is refused", async () => {
    const wider = overview(true);
    wider.requests = [{ ...wider.requests[0]!, ports: [22, 443], used_by: ["api", "runners"] }];
    vi.mocked(api.orgEgress).mockResolvedValueOnce(overview(true)).mockResolvedValue(wider);
    vi.mocked(api.approveOrgEgressRequest).mockRejectedValueOnce(new Error("the request was widened since you read it"));
    await view();
    expect(await screen.findByTestId("egress-opens")).toHaveTextContent("port 443, called by the API, the workers");
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/widened since you read it/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("egress-opens")).toHaveTextContent("ports 22, 443, called by the API, agent pods"));
  });

  it("does not call allowed a host the organisation's own settings refuse", async () => {
    const bounded = overview(true);
    bounded.rules[1]!.refused_by_bounds = "denied:example.test";
    vi.mocked(api.orgEgress).mockResolvedValue(bounded);
    await view();
    const table = await screen.findByTestId("egress-rules");
    const row = within(table).getByText("mcp.example.test").closest("tr")!;
    expect(within(row).getByText("closed by the settings").closest("[title]")).toHaveAttribute("title", expect.stringContaining("deny example.test"));
    expect(screen.getByText("1 allowed")).toBeInTheDocument();
    cleanup();
    await view(<EgressRulePage params={Promise.resolve({ id: "r2" })} />);
    expect(await screen.findByText(/deny example\.test, so every call to this host is refused/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/admin/egress/settings");
  });

  it("without the right to decide, the page only reads", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(false));
    await view();
    await screen.findByTestId("egress-rules");
    expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Select this row" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("opens on the hosts alone: no settings form, no activity, and nothing where nothing waits", async () => {
    memberships.list = [{ org: "acme", role: "org_admin", project_slug: null }];
    const quiet = overview(true);
    quiet.requests = [];
    vi.mocked(api.orgEgress).mockResolvedValue(quiet);
    await view();
    expect(await screen.findByRole("heading", { name: "Hosts Tranibor calls" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Requests" })).toBeNull();
    for (const name of ["What agents may reach", "Outbound proxy", "Network activity", "MCP gateway"])
      expect(screen.queryByRole("heading", { name })).toBeNull();
    for (const read of [api.policyCeiling, api.outboundProxy, api.networkActivity, api.mcpGateway])
      expect(read).not.toHaveBeenCalled();
    const tabs = within(screen.getByTestId("network-tabs")).getAllByRole("link");
    expect(tabs.map((tab) => [tab.textContent, tab.getAttribute("href"), tab.getAttribute("aria-current")])).toEqual([
      ["Hosts", "/admin/egress", "page"],
      ["Activity", "/admin/egress/activity", null],
      ["Settings", "/admin/egress/settings", null],
    ]);
  });

  it("says a host's port once, and its status only when a rule is closed", async () => {
    const ports = overview(true);
    ports.rules = [
      { ...ports.rules[0]!, host: "one.example.test", ports: [8080] },
      { ...ports.rules[1]!, host: "two.example.test", ports: [80, 443] },
    ];
    vi.mocked(api.orgEgress).mockResolvedValue(ports);
    await view();
    let table = await screen.findByTestId("egress-rules");
    expect(within(table).getByRole("link", { name: "one.example.test:8080" })).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: /^two\.example\.test ?ports 80, 443$/ })).toBeInTheDocument();
    expect(within(table).queryByRole("columnheader", { name: /Status/ })).toBeNull();
    cleanup();

    ports.rules[1]!.status = "revoked";
    await view();
    table = await screen.findByTestId("egress-rules");
    expect(within(table).getByRole("columnheader", { name: /Status/ })).toBeInTheDocument();
    expect(within(table).getByText("revoked")).toBeInTheDocument();
  });

  it("lists the hosts in a searchable, paged table whose Create button opens a page of its own (OR-1204-16)", async () => {
    const many = overview(true);
    many.rules = Array.from({ length: 30 }, (_, i) => ({
      id: `h${i}`,
      host: `host-${String(i).padStart(2, "0")}.example.test`,
      ports: [443],
      used_by: ["api"],
      status: "allowed",
      origin: i === 7 ? "org-connector:jira" : "manual",
    }));
    vi.mocked(api.orgEgress).mockResolvedValue(many);
    await view();
    const table = await screen.findByTestId("egress-rules");
    expect(within(table).getByRole("link", { name: /Add a host/ })).toHaveAttribute("href", "/admin/egress/new");
    expect(within(table).getByRole("link", { name: "host-00.example.test" })).toHaveAttribute("href", "/admin/egress/h0");
    expect(within(table).queryByText("host-29.example.test")).toBeNull();
    expect(within(table).getByText("1–25 of 30")).toBeInTheDocument();
    fireEvent.change(within(table).getByRole("searchbox"), { target: { value: "jira" } });
    expect(within(table).getByText("host-07.example.test")).toBeInTheDocument();
    expect(within(table).getByText("1–1 of 1")).toBeInTheDocument();
  });
});

describe("/admin/egress/settings", () => {
  it("says what is set in one line each, folded, and where the MCP gateway went", async () => {
    memberships.list = [{ org: "acme", role: "org_admin", project_slug: null }];
    vi.mocked(api.policyCeiling).mockResolvedValue({
      ceiling: { network: { allow_domains: null, deny_domains: ["evil.example"], per_host_per_minute: 60, builtin_web_tools: "deny" } },
    } as never);
    await view(<NetworkSettingsPage />);
    const bounds = (await screen.findByRole("heading", { name: "What agents may reach" })).closest("details")!;
    await waitFor(() =>
      expect(bounds.querySelector("summary")).toHaveTextContent("No cap · denied hosts: 1 · 60/min per host · built-in web tools denied"),
    );
    expect(bounds.open).toBe(false);
    const proxy = screen.getByRole("heading", { name: "Outbound proxy" }).closest("details")!;
    await waitFor(() => expect(proxy.querySelector("summary")).toHaveTextContent("Not set"));
    expect(proxy.open).toBe(false);
    expect(screen.getByRole("link", { name: "Connectors, MCP servers" })).toHaveAttribute("href", "/connectors/mcp-servers?view=gateway");
  });

  it("shows a member what agents may reach, but not the proxy, the gateway nor the activity", async () => {
    await view(<NetworkSettingsPage />);
    expect(await screen.findByRole("heading", { name: "What agents may reach" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Outbound proxy" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Connectors, MCP servers" })).toBeNull();
    expect(within(screen.getByTestId("network-tabs")).queryByRole("link", { name: "Activity" })).toBeNull();
    expect(api.outboundProxy).not.toHaveBeenCalled();
  });
});

describe("/admin/egress/activity", () => {
  it("links to opening a host only where an opening answers the refusal", async () => {
    memberships.list = [{ org: "acme", role: "org_admin", project_slug: null }];
    const row = { count: 1, runs: 1, projects: ["billing"], agents: [], last_at: "2026-12-22T10:00:00Z", decision: "denied" as const };
    vi.mocked(api.networkActivity).mockResolvedValue({
      rows: [
        { ...row, host: "opens.example.test", layer: "proxy", reason: "not_allowed" },
        { ...row, host: "denied.example.test", layer: "proxy", reason: "denied:denied.example.test" },
        { ...row, host: "bounds.example.test", layer: "broker", reason: "not_allowed" },
      ],
    } as never);
    await view(<NetworkActivityPage />);
    await screen.findByText("bounds.example.test");
    const links = screen.getAllByRole("link", { name: "Open this host" });
    expect(links).toHaveLength(1);
    expect(links[0]!.closest("tr")).toHaveTextContent("opens.example.test");
    const target = new URL(links[0]!.getAttribute("href")!, "http://x");
    expect(target.pathname).toBe("/admin/egress/new");
    expect(Object.fromEntries(target.searchParams)).toEqual({
      host: "opens.example.test",
      used_by: "runners",
      reason: "refused to the agents of billing",
    });
  });
});

describe("/admin/egress/new (OR-1204-16)", () => {
  it("opens several hosts filled in by the link, then goes back to the list", async () => {
    nav.query = "host=api.github.com,uploads.github.com&reason=the%20linked%20account%20reaches%20GitHub";
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view(<NewEgressRulePage />);
    const form = await screen.findByTestId("egress-new");
    expect(within(form).getByLabelText("Hosts")).toHaveValue("api.github.com\nuploads.github.com");
    expect(within(form).getByLabelText("Reason")).toHaveValue("the linked account reaches GitHub");
    expect(within(form).getByText(/Filled in by the page that sent you here/)).toBeInTheDocument();
    const open = await within(form).findByRole("button", { name: "Open" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/admin/egress"));
    expect(api.createOrgEgressRule).toHaveBeenCalledWith("acme", {
      host: "api.github.com",
      ports: [443],
      used_by: ["api"],
      reason: "the linked account reaches GitHub",
    });
    expect(api.createOrgEgressRule).toHaveBeenCalledWith("acme", expect.objectContaining({ host: "uploads.github.com" }));
  });

  it("refuses a bad port before calling, and keeps a host the API refused in the field", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    vi.mocked(api.createOrgEgressRule)
      .mockResolvedValueOnce({} as never)
      .mockRejectedValueOnce(new Error("`b.example.test` already has a live rule in acme"));
    await view(<NewEgressRulePage />);
    const form = await screen.findByTestId("egress-new");
    fireEvent.change(within(form).getByLabelText("Hosts"), { target: { value: "a.example.test, b.example.test" } });
    fireEvent.change(within(form).getByLabelText("Ports"), { target: { value: "443, 99999" } });
    const open = await within(form).findByRole("button", { name: "Open" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    expect(await within(form).findByText("99999 is not a port (1 to 65535).")).toBeInTheDocument();
    expect(api.createOrgEgressRule).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText("Ports"), { target: { value: "443, 8443" } });
    fireEvent.click(open);
    expect(await within(form).findByText(/Not done for b.example.test/)).toBeInTheDocument();
    expect(within(form).getByLabelText("Hosts")).toHaveValue("b.example.test");
    expect(api.createOrgEgressRule).toHaveBeenCalledWith("acme", expect.objectContaining({ host: "a.example.test", ports: [443, 8443] }));
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("without the right to decide, sends a request to the administrators instead", async () => {
    nav.query = "host=api.github.com";
    vi.mocked(api.orgEgress).mockResolvedValue(overview(false));
    await view(<NewEgressRulePage />);
    const ask = await screen.findByRole("button", { name: "Ask an administrator" });
    await waitFor(() => expect(ask).toBeEnabled());
    fireEvent.click(ask);
    expect(await screen.findByText(/Request sent for api.github.com/)).toBeInTheDocument();
    expect(api.requestOrgEgress).toHaveBeenCalledWith("acme", expect.objectContaining({ host: "api.github.com" }));
    expect(api.createOrgEgressRule).not.toHaveBeenCalled();
  });
});

describe("/admin/egress/<id> (OR-1204-16)", () => {
  const page = (id: string) => <EgressRulePage params={Promise.resolve({ id })} />;

  it("changes an allowed host's ports, families and reason in place", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view(page("r2"));
    const rule = await screen.findByTestId("egress-rule");
    fireEvent.change(within(rule).getByLabelText("Ports"), { target: { value: "443, 8443" } });
    fireEvent.click(within(rule).getByRole("checkbox", { name: "the workers" }));
    fireEvent.change(within(rule).getByLabelText("Reason"), { target: { value: "the vendor's MCP server" } });
    fireEvent.click(within(rule).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.updateOrgEgressRule).toHaveBeenCalledWith("acme", "r2", {
        ports: [443, 8443],
        used_by: ["api", "workers"],
        reason: "the vendor's MCP server",
      }),
    );
    expect(await within(rule).findByText("Saved.")).toBeInTheDocument();
  });

  it("names what uses the host, says when nothing known does, and what a revocation stops", async () => {
    const used = overview(true);
    used.rules[0] = { ...used.rules[0]!, uses: [{ kind: "knowledge_source", name: "The site", ref: "handbook" }] };
    used.rules[1] = { ...used.rules[1]!, uses: [], unused: true };
    vi.mocked(api.orgEgress).mockResolvedValue(used);
    await view(page("r1"));
    expect(await screen.findByRole("link", { name: "The site" })).toHaveAttribute("href", "/knowledge/handbook");
    fireEvent.click(screen.getByRole("button", { name: "Revoke this host" }));
    expect(screen.getByTestId("confirmation")).toHaveTextContent("stops working: The site.");
    cleanup();
    await view(page("r2"));
    expect(await screen.findByText(/no connector and no knowledge source names this host any more/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Revoke this host" }));
    expect(screen.getByTestId("confirmation")).not.toHaveTextContent("stops working");
  });

  it("revokes the host after a confirmation", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view(page("r1"));
    fireEvent.click(await screen.findByRole("button", { name: "Revoke this host" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(api.revokeOrgEgressRule).toHaveBeenCalledWith("acme", "r1"));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/admin/egress"));
  });

  it("only reads for a member, decides a request, and links a closed rule to opening it again", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(false));
    await view(page("r2"));
    expect(await screen.findByText("Only an administrator of acme changes a rule.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();

    const closed = overview(true);
    closed.rules[0] = { ...closed.rules[0]!, status: "revoked", reason: "old" };
    vi.mocked(api.orgEgress).mockResolvedValue(closed);
    await view(page("r1"));
    expect(await screen.findByRole("link", { name: "Open it again" })).toHaveAttribute(
      "href",
      "/admin/egress/new?host=api.github.com&reason=old&used_by=api&ports=443",
    );

    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view(page("q1"));
    fireEvent.click(await screen.findByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(api.refuseOrgEgressRequest).toHaveBeenCalledWith("acme", "q1"));
  });
});
