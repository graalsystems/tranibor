import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EgressRulePage from "@/app/admin/egress/[id]/page";
import NewEgressRulePage from "@/app/admin/egress/new/page";
import EgressPage from "@/app/admin/egress/page";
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
      networkActivity: vi.fn().mockResolvedValue({ items: [] }),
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
    expect(screen.getByTestId("egress-rules").textContent).toContain("org-connector:vendor");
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
    await waitFor(() => expect(api.approveOrgEgressRequest).toHaveBeenCalledWith("acme", "q1"));
  });

  it("without the right to decide, the page only reads", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(false));
    await view();
    await screen.findByTestId("egress-rules");
    expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Select this row" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("gathers the network in one page: what agents may reach, the hosts, the proxy and the activity (S44-04)", async () => {
    memberships.list = [{ org: "acme", role: "org_admin", project_slug: null }];
    vi.mocked(api.orgEgress).mockResolvedValue(overview(true));
    await view();
    expect(await screen.findByRole("heading", { name: "What agents may reach" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Hosts Tranibor calls" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Outbound proxy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Network activity" })).toBeInTheDocument();
  });

  it("shows a member what agents may reach, but not the proxy and the activity", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue(overview(false));
    await view();
    expect(await screen.findByRole("heading", { name: "What agents may reach" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Outbound proxy" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Network activity" })).toBeNull();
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
