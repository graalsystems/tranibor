import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Avatar } from "@/components/accounts/avatar";
import { MemberProfileView } from "@/components/member-profile";
import { api, ApiError } from "@/lib/api";
import type { MemberProfile } from "@/lib/types";

/** A member's profile page (S66-42, ADR 0162): one read, what the caller may see. */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/admin/members/u2" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      memberProfile: vi.fn(),
      addMember: vi.fn(),
      removeMemberEverywhere: vi.fn(),
      revokeMemberSessions: vi.fn(),
      memberLinkedAccounts: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
    },
  };
});

const BASIC: MemberProfile = {
  user_id: "u2",
  org: "acme",
  view: "basic",
  status: "active",
  display_name: "Léa",
  given_name: "Léa",
  family_name: "Martin",
  job_title: "Release manager",
  department: "Payments",
  email: "lea@acme.dev",
  avatar_url: "/api/v1/users/u2/avatar?v=3f2a",
  org_role: "contributor",
  project_roles: [{ project_slug: "billing-api", project_name: "Billing API", role: "project_owner" }],
  groups: [
    { slug: "platform-team", name: "Platform team", source: "internal" },
    { slug: "payments", name: "Payments", source: "scim" },
    { slug: "release-captains", name: "release-captains", source: "identity_provider" },
  ],
  origin: null,
  last_login_at: null,
  sessions: null,
  work: null,
  administration: null,
};

const FULL: MemberProfile = {
  ...BASIC,
  view: "full",
  origin: "identity_provider",
  last_login_at: "2026-11-14T08:00:00Z",
  sessions: { open: 2, last_activity_at: "2026-11-14T09:00:00Z" },
  work: {
    pending_requests: [
      {
        id: "hr-1",
        work_item_id: "w1",
        work_item_key: "BILL-42",
        work_item_title: "Refund an invoice",
        project_slug: "billing-api",
        kind: "approval",
        requested_at: "2026-11-14T07:00:00Z",
        due_at: null,
        via: "person",
        group: null,
      },
      {
        id: "hr-2",
        work_item_id: "w2",
        work_item_key: "BILL-43",
        work_item_title: "Export as PDF",
        project_slug: "billing-api",
        kind: "approval",
        requested_at: "2026-11-14T06:00:00Z",
        due_at: null,
        via: "group",
        group: "release-captains",
      },
    ],
    decisions: [
      {
        request_id: "hr-0",
        work_item_id: "w3",
        work_item_key: "BILL-41",
        work_item_title: "Rate limit",
        project_slug: "billing-api",
        kind: "approval",
        approved: false,
        decided_at: "2026-11-13T07:00:00Z",
      },
    ],
    runs: [
      {
        id: "r3",
        work_item_id: "w1",
        work_item_key: "BILL-42",
        project_slug: "billing-api",
        stage_role: "implement",
        status: "succeeded",
        started_at: "2026-11-14T07:30:00Z",
        cost_usd: 0.84,
      },
    ],
    spend_month_usd: 12.4,
  },
  administration: {
    api_tokens: 3,
    audit: [
      {
        id: "a-1",
        actor_id: "u1",
        actor_kind: "user",
        action: "member.add",
        target_type: "user",
        target_id: "u2",
        payload: {},
        ts: "2026-11-01T07:00:00Z",
      },
    ],
  },
};

function wrap(props: { canManage?: boolean; isSelf?: boolean } = {}) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemberProfileView org="acme" userId="u2" canManage={props.canManage ?? false} isSelf={props.isSelf ?? false} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.mocked(api.memberProfile).mockReset();
});

describe("a member's profile", () => {
  it("shows an administrator everything: account, work, linked accounts and administration", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(FULL);
    wrap({ canManage: true });
    const header = await screen.findByTestId("profile-header");
    expect(within(header).getByText("Léa Martin")).toBeTruthy();
    expect(within(header).getByText("Release manager · Payments")).toBeTruthy();
    expect(within(header).getByText("lea@acme.dev")).toBeTruthy();
    expect(within(header).getByTestId("profile-status").textContent).toBe("Active");
    expect(within(header).getByText("Identity provider sign-in")).toBeTruthy();
    expect(within(header).getByTestId("profile-sessions").textContent).toMatch(/^Open sessions: 2 \(last activity .+\)$/);
    // The photo is the one served on this origin.
    expect(within(header).getByTestId("avatar-photo").getAttribute("src")).toBe("/api/v1/users/u2/avatar?v=3f2a");

    const groups = screen.getAllByTestId("profile-group");
    // Each source is named once; a short list needs no click.
    expect(screen.getAllByTestId("group-source").map((s) => s.textContent)).toEqual([
      "Internal",
      "Identity provider (SCIM)",
      "Identity provider (sign-in)",
    ]);
    expect(groups[2]!.textContent).toBe("release-captains");
    expect(screen.queryByRole("button", { name: /Received at sign-in/ })).toBeNull();
    expect(within(groups[0]!).getByRole("link", { name: "Platform team" }).getAttribute("href")).toBe("/admin/groups/platform-team");
    expect(within(groups[2]!).queryByRole("link")).toBeNull();
    expect(screen.getByRole("link", { name: "Billing API" }).getAttribute("href")).toBe("/p/billing-api");

    const pending = screen.getAllByTestId("profile-pending");
    expect(pending).toHaveLength(2);
    expect(within(pending[0]!).getByText("To them")).toBeTruthy();
    expect(pending[1]!.textContent).toContain("Via release-captains");
    expect(within(pending[0]!).getByRole("link", { name: "BILL-42" }).getAttribute("href")).toBe("/p/billing-api/items/w1");
    expect(within(screen.getByTestId("profile-decision")).getByText("Rejected")).toBeTruthy();
    expect(within(screen.getByTestId("profile-run")).getByRole("link", { name: /^Run / }).getAttribute("href")).toBe("/p/billing-api/runs/r3");
    // Someone else's page: the figure is their team projects' only (ADR 0344 §9), and says so.
    expect(screen.getByTestId("profile-spend").textContent).toContain("Spend in team projects this month US$12.40");

    const administration = screen.getByTestId("profile-administration");
    expect(within(administration).getByTestId("profile-tokens").textContent).toBe("API tokens: 3");
    // Folded: its summary says what it holds.
    expect(administration.querySelector("details")!.open).toBe(false);
    const entry = administration.querySelector('a[href="/admin/audit/a-1"]')!;
    expect(entry.getAttribute("title")).toBe("member.add");
    expect(entry.textContent).not.toBe("member.add");
    expect(within(administration).getByText("Target")).toBeTruthy();
    // An administrator declares linked accounts here.
    const linked = screen.getByTestId("profile-linked-accounts");
    expect(await within(linked).findByRole("button", { name: "Declare an account" })).toBeTruthy();
  });

  it("shows another member the card alone: no account, work, linked accounts or administration", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(BASIC);
    wrap();
    await screen.findByTestId("profile-header");
    expect(screen.getByText("Léa Martin")).toBeTruthy();
    expect(screen.getAllByTestId("profile-group")).toHaveLength(3);
    expect(screen.queryByTestId("profile-account")).toBeNull();
    expect(screen.queryByTestId("profile-work")).toBeNull();
    expect(screen.queryByTestId("profile-administration")).toBeNull();
    expect(screen.queryByTestId("profile-linked-accounts")).toBeNull();
    expect(api.memberLinkedAccounts).not.toHaveBeenCalled();
  });

  it("shows the person their own linked accounts, read-only", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, administration: null });
    wrap({ isSelf: true });
    const linked = await screen.findByTestId("profile-linked-accounts");
    expect(within(linked).queryByRole("button")).toBeNull();
    expect(within(linked).getByRole("link", { name: "My account" }).getAttribute("href")).toBe("/account#linked-accounts");
    expect(screen.getByTestId("profile-spend").textContent).toContain("Assistant spend this month US$12.40");
    expect(screen.queryByTestId("profile-administration")).toBeNull();
  });

  it("says when a person has left the organisation", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, status: "former", org_role: null, groups: [] });
    wrap({ canManage: true });
    expect((await screen.findByTestId("profile-status")).textContent).toBe("No longer in the organisation");
    expect(screen.queryByTestId("profile-linked-accounts")).toBeNull();
  });

  it("counts the sign-in's groups when they are many, and lists them on demand", async () => {
    const many = ["a", "b", "c", "viewers"].map((slug) => ({ slug, name: slug, source: "identity_provider" as const }));
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, groups: many });
    wrap({ canManage: true });
    const toggle = await screen.findByRole("button", { name: "Received at sign-in: 4" });
    const panel = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(panel.hidden).toBe(true);
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(panel.hidden).toBe(false);
    expect(within(panel).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["a", "b", "c", "viewers"]);
  });

  it("says which role the identity provider sets, and that it undoes a role change or a removal (OR-1222-provider-role)", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, provider_role: "viewer" });
    wrap({ canManage: true });
    const role = await screen.findByLabelText("Role of lea@acme.dev");
    expect(screen.getByTestId("profile-provider-role").textContent).toBe("Set by the identity provider at each sign-in: Viewer");
    expect(screen.queryByText(/Their identity provider/)).toBeNull();
    fireEvent.change(role, { target: { value: "approver" } });
    expect(screen.getByText(/gives them the role Viewer at each sign-in, and it replaces this one/)).toBeTruthy();
    // The role the provider itself sets is not undone.
    fireEvent.change(role, { target: { value: "viewer" } });
    expect(screen.queryByText(/Their identity provider/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More actions for Léa Martin" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the organisation" }));
    expect(screen.getByText(/gives them the role Viewer in acme at each sign-in: they are a member again/)).toBeTruthy();
    cleanup();
    // Groups that give no role here undo nothing: nothing is said.
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, provider_role: null });
    wrap({ canManage: true });
    fireEvent.change(await screen.findByLabelText("Role of lea@acme.dev"), { target: { value: "approver" } });
    expect(screen.queryByText(/identity provider at each|Their identity provider/)).toBeNull();
  });

  it("says in one sentence that nothing happens, rather than in three empty cards (OR-1222-member-page)", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({
      ...FULL,
      work: { pending_requests: [], decisions: [], runs: [], spend_month_usd: 0 },
    });
    wrap({ canManage: true });
    const work = await screen.findByTestId("profile-work");
    expect(within(work).getByText("Nothing waiting, no decision, no run.")).toBeTruthy();
    expect(within(work).getAllByRole("heading")).toHaveLength(1);
  });

  it("says when a waiting request is due, and that it is late", async () => {
    const [asked, other] = FULL.work!.pending_requests;
    const hours = (n: number) => new Date(Date.now() + n * 3_600_000).toISOString();
    vi.mocked(api.memberProfile).mockResolvedValue({
      ...FULL,
      work: { ...FULL.work!, pending_requests: [{ ...asked!, due_at: hours(-3) }, { ...other!, due_at: hours(3) }] },
    });
    wrap({ canManage: true });
    const [late, due] = await screen.findAllByTestId("profile-pending");
    expect(within(late!).getByText("Late, due 3 hours ago")).toBeTruthy();
    expect(within(due!).getByText("Due in 3 hours")).toBeTruthy();
  });

  it("lists the first ten waiting requests, and the others on demand", async () => {
    const asked = FULL.work!.pending_requests[0]!;
    const many = Array.from({ length: 12 }, (_, n) => ({ ...asked, id: `w-${n}`, work_item_key: `BILL-${n}` }));
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, work: { ...FULL.work!, pending_requests: many } });
    wrap({ canManage: true });
    expect(await screen.findAllByTestId("profile-pending")).toHaveLength(10);
    fireEvent.click(screen.getByRole("button", { name: "Show all 12" }));
    expect(screen.getAllByTestId("profile-pending")).toHaveLength(12);
    expect(screen.queryByRole("button", { name: /^Show all/ })).toBeNull();
  });

  it("says when the person is not a member", async () => {
    vi.mocked(api.memberProfile).mockRejectedValue(new ApiError(404, { title: "Not Found", detail: "Member u2 not found" }));
    wrap();
    expect(await screen.findByText("This person is not a member of acme.")).toBeTruthy();
  });

  it("says when the caller is not in the organisation", async () => {
    vi.mocked(api.memberProfile).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "no" }));
    wrap();
    expect(await screen.findByText(/requires being a member of acme/)).toBeTruthy();
  });
});

describe("what moved from the members' list to the member's page (OR-1204-15)", () => {
  it("an administrator changes the organisation role once confirmed", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(FULL);
    vi.mocked(api.addMember).mockResolvedValue({ org: "acme", role: "approver" });
    wrap({ canManage: true });
    const access = await screen.findByTestId("profile-access");
    const role = within(access).getByLabelText("Role of lea@acme.dev");
    expect((role as HTMLSelectElement).value).toBe("contributor");
    fireEvent.change(role, { target: { value: "approver" } });
    expect(api.addMember).not.toHaveBeenCalled();
    fireEvent.click(within(access).getByRole("button", { name: "Make lea@acme.dev Approver" }));
    await waitFor(() =>
      expect(api.addMember).toHaveBeenCalledWith("acme", { email: "lea@acme.dev", role: "approver", project_slug: null }),
    );
    expect(await within(access).findByText("lea@acme.dev is now Approver")).toBeTruthy();
  });

  it("an administrator removes the member from the organisation, then goes back to the list", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(FULL);
    vi.mocked(api.removeMemberEverywhere).mockResolvedValue(undefined);
    wrap({ canManage: true });
    const header = await screen.findByTestId("profile-header");
    const more = within(header).getByRole("button", { name: "More actions for Léa Martin" });
    // Not next to the role: in the header's menu, then confirmed. Cancelling removes nobody.
    expect(within(screen.getByTestId("profile-access")).queryByRole("button", { name: /Remove/ })).toBeNull();
    fireEvent.click(more);
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the organisation" }));
    fireEvent.click(within(header).getByRole("button", { name: "Cancel" }));
    expect(document.activeElement).toBe(more);
    expect(api.removeMemberEverywhere).not.toHaveBeenCalled();
    fireEvent.click(more);
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the organisation" }));
    // What goes is named before it goes: the roles, the projects, the sessions.
    expect(within(screen.getByTestId("profile-leaves")).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Organisation role — Contributor",
      "Project roles — Billing API",
      "Open sessions: 2",
      "API tokens: 3, except those that still serve in another organisation",
    ]);
    fireEvent.click(within(header).getByRole("button", { name: "Remove from the organisation" }));
    await waitFor(() => expect(api.removeMemberEverywhere).toHaveBeenCalledWith("acme", "u2"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin/members"));
  });

  it("removes a person who holds project roles only", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, org_role: null, sessions: { open: 0, last_activity_at: null }, administration: null });
    wrap({ canManage: true });
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Léa Martin" }));
    expect(screen.queryByRole("menuitem", { name: "End all their sessions" })).toBeNull(); // none is open
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from the organisation" }));
    expect(screen.getByTestId("profile-leaves").textContent).toBe("Project roles — Billing API");
  });

  it("an administrator ends the member's sessions, with a reason, and the member stays", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(FULL);
    vi.mocked(api.revokeMemberSessions).mockResolvedValue({ revoked: "lea@acme.dev", ended: 2 });
    vi.mocked(api.removeMemberEverywhere).mockClear();
    wrap({ canManage: true });
    const header = await screen.findByTestId("profile-header");
    fireEvent.click(within(header).getByRole("button", { name: "More actions for Léa Martin" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "End all their sessions" }));
    const confirm = within(header).getByRole("button", { name: "End all their sessions" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(header).getByRole("textbox"), { target: { value: "lost laptop" } });
    fireEvent.click(confirm);
    await waitFor(() => expect(api.revokeMemberSessions).toHaveBeenCalledWith("acme", "lea@acme.dev", "lost laptop"));
    expect((await within(header).findByRole("status")).textContent).toBe("Sessions ended: 2");
    expect(api.removeMemberEverywhere).not.toHaveBeenCalled();
  });

  it("does not offer to end one's own sessions here", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(FULL);
    wrap({ canManage: true, isSelf: true });
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Léa Martin" }));
    expect(screen.queryByRole("menuitem", { name: "End all their sessions" })).toBeNull();
  });

  it("the page's title is the person's name", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(BASIC);
    wrap();
    expect(await screen.findByRole("heading", { level: 1, name: "Léa Martin" })).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("anyone else reads the role, with nothing to change", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue(BASIC);
    wrap();
    const access = await screen.findByTestId("profile-access");
    expect(within(access).getByText("Contributor")).toBeTruthy();
    expect(within(access).queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: /More actions/ })).toBeNull();
  });

  it("says a person who never signed in is invited", async () => {
    vi.mocked(api.memberProfile).mockResolvedValue({ ...FULL, last_login_at: null });
    wrap({ canManage: true });
    expect((await screen.findByTestId("profile-status")).textContent).toBe("Invited");
  });
});

describe("a person's avatar", () => {
  it("shows the initials without a photo", () => {
    render(<Avatar name="Léa Martin" />);
    expect(screen.getByTestId("avatar-initials").textContent).toBe("LM");
  });
});
