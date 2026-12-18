import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import InviteMemberPage from "@/app/admin/members/new/page";
import MembersPage from "@/app/admin/members/page";
import { adminGroups, adminTrail, sectionOf } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import type { Membership } from "@/lib/types";
import { offered } from "./pick";

/** The members' list (OR-1204-14, ADR 0265): a read-only table, a row per person, Invite on its own page. */
const push = vi.hoisted(() => vi.fn());
const session = vi.hoisted(() => ({
  current: {
    org: "acme",
    me: { id: "u-admin", email: "augustin@acme.dev", memberships: [{ org: "acme", project_slug: null, role: "org_admin" }] },
  } as Record<string, unknown>,
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/admin/members" }));
vi.mock("@/lib/session", () => ({ useSession: () => session.current }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      members: vi.fn(),
      addMember: vi.fn(),
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "billing-api", name: "Billing API" }], meta: { has_more: false } }),
      allProjects: vi.fn().mockResolvedValue([{ slug: "billing-api", name: "Billing API" }]),
    },
  };
});

const M = (over: Partial<Membership> & { email: string; role: Membership["role"] }): Membership => ({
  org: "acme",
  user_id: `id-${over.email}`,
  project_slug: null,
  given_name: null,
  family_name: null,
  display_name: null,
  last_login_at: null,
  active: null,
  ...over,
});

const LEA = {
  email: "lea@acme.dev",
  given_name: "Léa", // lang: fr-ok
  family_name: "Martin",
  last_login_at: "2026-12-01T08:00:00Z",
  active: true,
};

function wrap(node: React.ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.mocked(api.members).mockReset();
  push.mockReset();
});

describe("the organisation's members, as a table (OR-1204-14)", () => {
  it("one read-only row per person: id, last name, first name, e-mail, role, last sign-in, status", async () => {
    vi.mocked(api.members).mockResolvedValue({
      items: [
        M({ ...LEA, role: "contributor" }),
        M({ ...LEA, role: "project_owner", project_slug: "billing-api" }),
        M({ email: "new@acme.dev", role: "viewer", active: false }),
      ],
      meta: { has_more: false, next_cursor: null },
    });
    wrap(<MembersPage />);
    const table = within(await screen.findByTestId("members")).getByRole("table");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "ID",
      "Last name",
      "First name",
      "E-mail",
      "Role",
      "Last sign-in",
      "Status",
    ]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const lea = rows.find((r) => r.textContent?.includes("lea@acme.dev"))!;
    const cells = within(lea).getAllByRole("cell").map((c) => c.textContent);
    expect(cells.slice(1, 5)).toEqual(["Martin", "Léa", "lea@acme.dev", "Contributor"]); // lang: fr-ok
    expect(cells[6]).toBe("Active");
    const invited = rows.find((r) => r.textContent?.includes("new@acme.dev"))!;
    expect(within(invited).getAllByRole("cell").map((c) => c.textContent).slice(5)).toEqual(["Never", "Invited"]);
    // Read-only: no editor, no button in a row.
    expect(within(table).queryByRole("combobox")).toBeNull();
    expect(within(table).queryByRole("button", { name: /Remove/ })).toBeNull();
    // No linked accounts on the list any more: they are on the member's page.
    expect(screen.queryByText("Linked forge accounts")).toBeNull();
    // A row opens the member's page.
    expect(within(lea).getAllByRole("link")[0]!.getAttribute("href")).toBe("/admin/members/id-lea%40acme.dev");
    fireEvent.click(within(lea).getAllByRole("cell")[3]!);
    expect(push).toHaveBeenCalledWith("/admin/members/id-lea%40acme.dev");
    // Invite opens a page of its own.
    expect(screen.getByRole("link", { name: "Invite a member" }).getAttribute("href")).toBe("/admin/members/new");
  });

  it("reads every page before the table, so one person straddling two pages is one row", async () => {
    vi.mocked(api.members)
      .mockResolvedValueOnce({ items: [M({ ...LEA, role: "contributor" })], meta: { has_more: true, next_cursor: "c1" } })
      .mockResolvedValueOnce({
        items: [M({ ...LEA, role: "project_owner", project_slug: "billing-api" }), M({ email: "zoe@acme.dev", role: "viewer" })],
        meta: { has_more: false, next_cursor: null },
      });
    wrap(<MembersPage />);
    const table = within(await screen.findByTestId("members")).getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(api.members).toHaveBeenLastCalledWith("acme", expect.objectContaining({ cursor: "c1" }));
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "martin" } });
    expect(within(table).getAllByRole("row")).toHaveLength(2);
  });

  it("a member who does not administer sees no Invite and no sign-ins", async () => {
    session.current = { org: "acme", me: { id: "u2", email: "lea@acme.dev", memberships: [{ org: "acme", project_slug: null, role: "contributor" }] } };
    vi.mocked(api.members).mockResolvedValue({
      items: [M({ ...LEA, role: "contributor", last_login_at: null, active: null })],
      meta: { has_more: false, next_cursor: null },
    });
    wrap(<MembersPage />);
    const table = within(await screen.findByTestId("members")).getByRole("table");
    const cells = within(within(table).getAllByRole("row")[1]!).getAllByRole("cell").map((c) => c.textContent);
    expect(cells.slice(5)).toEqual(["—", "—"]);
    expect(screen.queryByRole("link", { name: "Invite a member" })).toBeNull();
  });
});

describe("inviting a member, on a page of its own (OR-1204-14)", () => {
  it("invites to the organisation, then opens the member's page", async () => {
    session.current = {
      org: "acme",
      me: { id: "u-admin", email: "augustin@acme.dev", memberships: [{ org: "acme", project_slug: null, role: "org_admin" }] },
    };
    vi.mocked(api.addMember).mockResolvedValue(M({ email: "ana@acme.dev", role: "approver", user_id: "u-ana" }));
    wrap(<InviteMemberPage />);
    fireEvent.change(screen.getByLabelText("Member e-mail"), { target: { value: "ana@acme.dev" } });
    fireEvent.click(screen.getByLabelText("Scope"));
    await waitFor(() => expect(offered(screen.getByLabelText("Scope"))).toEqual(["", "billing-api"]));
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "approver" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    await waitFor(() =>
      expect(api.addMember).toHaveBeenCalledWith("acme", { email: "ana@acme.dev", role: "approver", project_slug: null }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin/members/u-ana"));
  });

  it("is refused to a member who does not administer", () => {
    session.current = { org: "acme", me: { id: "u2", email: "lea@acme.dev", memberships: [{ org: "acme", project_slug: null, role: "contributor" }] } };
    wrap(<InviteMemberPage />);
    expect(screen.getByText("Inviting members of acme is for its administrators.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  });

  it("the trail names the invitation page", () => {
    const groups = adminGroups([]);
    const trail = adminTrail("/admin/members/new", sectionOf("/admin/members/new", groups));
    expect(trail.at(-1)).toEqual({ label: "Invite a member" });
  });
});
