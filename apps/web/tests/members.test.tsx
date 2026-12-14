import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import { InviteMemberForm } from "@/components/invite-member-form";
import { peopleOf, PROJECT_ROLES } from "@/components/members";
import { MembersTable, managesProject } from "@/components/members-table";
import InviteProjectMemberPage from "@/app/p/[slug]/members/new/page";
import { api } from "@/lib/api";
import type { Membership } from "@/lib/types";
import { pick } from "./pick";

/** Members per scope (S30-06, plan item 9): a person appears once; no `org_admin` on a project row. */
const session = vi.hoisted(() => ({
  me: {
    email: "lea@acme.dev",
    memberships: [{ org: "acme", role: "project_owner", project_slug: "billing-api" }],
  } as { email: string; memberships: { org: string; role: string; project_slug: string | null }[] },
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: session.me }) }));
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/p/billing-api/members",
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      members: vi.fn(),
      addMember: vi.fn().mockResolvedValue({}),
      removeMember: vi.fn().mockResolvedValue(undefined),
      projects: vi.fn().mockResolvedValue({
        items: [
          { slug: "billing-api", name: "Billing API" },
          { slug: "checkout-web", name: "Checkout Web" },
        ],
        meta: { has_more: false },
      }),
      allProjects: vi.fn().mockResolvedValue([
          { slug: "billing-api", name: "Billing API" },
          { slug: "checkout-web", name: "Checkout Web" },
        ]),
    },
  };
});

const M = (email: string, role: string, project_slug?: string): Membership =>
  ({ org: "acme", user_id: email, email, role, project_slug: project_slug ?? null }) as Membership;

const MEMBERSHIPS = [
  M("augustin@acme.dev", "org_admin"),
  M("lea@acme.dev", "contributor"),
  M("lea@acme.dev", "project_owner", "billing-api"),
  M("marc@acme.dev", "contributor", "checkout-web"),
];

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function wrap(project = "billing-api") {
  render(
    <QueryClientProvider client={client()}>
      <MembersTable project={project} />
    </QueryClientProvider>,
  );
}

const options = (select: HTMLElement) => within(select).getAllByRole("option").map((o) => o.getAttribute("value"));
const row = (email: string) => screen.getByText(email).closest("tr")!;

describe("members per scope", () => {
  it("one row per person: their organisation role, and their projects", () => {
    const people = peopleOf(MEMBERSHIPS);
    expect(people.map((p) => p.email)).toEqual(["augustin@acme.dev", "lea@acme.dev", "marc@acme.dev"]);
    expect(people[1]).toMatchObject({ orgRole: "contributor", projects: [{ slug: "billing-api", role: "project_owner" }] });
    expect(people[2]).toMatchObject({ orgRole: null, projects: [{ slug: "checkout-web", role: "contributor" }] });
  });

  it("the organisation's invitation offers a project picker, and no org_admin on a project", async () => {
    render(
      <QueryClientProvider client={client()}>
        <InviteMemberForm org="acme" onInvited={vi.fn()} onRefused={vi.fn()} />
      </QueryClientProvider>,
    );
    const scope = screen.getByLabelText("Scope");
    expect(scope).toHaveValue("The whole organisation");
    expect(options(screen.getByLabelText("Role"))).toContain("org_admin");
    await pick(scope, "billing-api");
    expect(scope).toHaveValue("Billing API");
    expect(options(screen.getByLabelText("Role"))).not.toContain("org_admin");
  });

  it("a project's invitation offers project roles only, and no scope", () => {
    render(
      <QueryClientProvider client={client()}>
        <InviteMemberForm org="acme" project="billing-api" onInvited={vi.fn()} onRefused={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(options(screen.getByLabelText("Role"))).toEqual([...PROJECT_ROLES]);
    expect(screen.queryByLabelText("Scope")).toBeNull();
  });

  it("an organisation administrator or the project's owner manages its members, nobody else", () => {
    const m = (role: string, project_slug: string | null) => [{ org: "acme", role, project_slug }] as Membership[];
    expect(managesProject(m("org_admin", null), "acme", "billing-api")).toBe(true);
    expect(managesProject(m("project_owner", "billing-api"), "acme", "billing-api")).toBe(true);
    expect(managesProject(m("project_owner", "checkout-web"), "acme", "billing-api")).toBe(false);
    expect(managesProject(m("contributor", null), "acme", "billing-api")).toBe(false);
  });
});

/** The project's members are the console's table (rule A, ADR 0265, OR-1204A-project-members). */
describe("a project's members table", () => {
  it("lists the project's members read-only, with their project role, each opening the member's page", async () => {
    vi.mocked(api.members).mockReset();
    vi.mocked(api.members).mockResolvedValue({
      items: [M("lea@acme.dev", "project_owner", "billing-api"), M("zoe@acme.dev", "viewer", "billing-api")],
      meta: { has_more: false, next_cursor: null },
    });
    wrap();
    await screen.findByTestId("members");
    expect(api.members).toHaveBeenCalledWith("acme", expect.objectContaining({ project: "billing-api" }));
    expect(row("lea@acme.dev")).toHaveTextContent("Project owner");
    expect(within(row("lea@acme.dev")).queryByRole("combobox")).toBeNull();
    expect(screen.getByRole("link", { name: "lea@acme.dev" })).toHaveAttribute("href", "/admin/members/lea%40acme.dev");
    expect(screen.getByRole("link", { name: "Invite a member" })).toHaveAttribute("href", "/p/billing-api/members/new");
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "viewer" } });
    expect(screen.queryByText("lea@acme.dev")).toBeNull();
    expect(screen.getByText("zoe@acme.dev")).toBeInTheDocument();
  });

  it("reads every page before the table (ADR 0265 §6)", async () => {
    vi.mocked(api.members).mockReset();
    vi.mocked(api.members)
      .mockResolvedValueOnce({ items: [M("ana@acme.dev", "contributor", "billing-api")], meta: { has_more: true, next_cursor: "c1" } })
      .mockResolvedValueOnce({ items: [M("zoe@acme.dev", "viewer", "billing-api")], meta: { has_more: false, next_cursor: null } });
    wrap();
    expect(await screen.findByText("zoe@acme.dev")).toBeInTheDocument();
    expect(screen.getByText("ana@acme.dev")).toBeInTheDocument();
    expect(api.members).toHaveBeenLastCalledWith("acme", expect.objectContaining({ cursor: "c1" }));
  });

  it("gives the ticked members another project role once confirmed, and warns whoever lowers themself", async () => {
    vi.mocked(api.members).mockReset();
    vi.mocked(api.members).mockResolvedValue({
      items: [M("lea@acme.dev", "project_owner", "billing-api"), M("zoe@acme.dev", "viewer", "billing-api")],
      meta: { has_more: false, next_cursor: null },
    });
    vi.mocked(api.addMember).mockClear();
    wrap();
    await screen.findByTestId("members");
    fireEvent.change(screen.getByLabelText("Project role to give"), { target: { value: "approver" } });
    fireEvent.click(within(row("lea@acme.dev")).getByRole("checkbox"));
    fireEvent.click(within(row("zoe@acme.dev")).getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Give this role" }));
    const confirmation = screen.getByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Make these 2 member(s) Approver on billing-api: lea@acme.dev, zoe@acme.dev?");
    expect(confirmation).toHaveTextContent("You are among them");
    expect(api.addMember).not.toHaveBeenCalled();
    fireEvent.click(within(confirmation).getByRole("button", { name: "Give this role" }));
    await waitFor(() => expect(api.addMember).toHaveBeenCalledTimes(2));
    expect(api.addMember).toHaveBeenCalledWith("acme", { email: "zoe@acme.dev", role: "approver", project_slug: "billing-api" });
    expect(await screen.findByTestId("members-outcome")).toHaveTextContent("Done for 2.");
  });

  it("removes the ticked members from the project once confirmed, naming a refusal", async () => {
    vi.mocked(api.members).mockReset();
    vi.mocked(api.members).mockResolvedValue({
      items: [M("ana@acme.dev", "contributor", "billing-api"), M("zoe@acme.dev", "viewer", "billing-api")],
      meta: { has_more: false, next_cursor: null },
    });
    vi.mocked(api.removeMember).mockReset();
    vi.mocked(api.removeMember)
      .mockResolvedValueOnce(undefined as never)
      .mockRejectedValueOnce(new Error("the last owner stays"));
    wrap();
    await screen.findByTestId("members");
    fireEvent.click(within(row("ana@acme.dev")).getByRole("checkbox"));
    fireEvent.click(within(row("zoe@acme.dev")).getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Remove from the project" }));
    expect(api.removeMember).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Remove from the project" }));
    await waitFor(() => expect(api.removeMember).toHaveBeenCalledTimes(2));
    expect(api.removeMember).toHaveBeenCalledWith("acme", "ana@acme.dev", "billing-api");
    expect(await screen.findByTestId("members-outcome")).toHaveTextContent("zoe@acme.dev: the last owner stays");
  });

  it("offers no gesture and no invitation to a member who does not manage the project", async () => {
    session.me = { email: "zoe@acme.dev", memberships: [{ org: "acme", role: "viewer", project_slug: "billing-api" }] };
    vi.mocked(api.members).mockReset();
    vi.mocked(api.members).mockResolvedValue({
      items: [M("zoe@acme.dev", "viewer", "billing-api")],
      meta: { has_more: false, next_cursor: null },
    });
    wrap();
    await screen.findByTestId("members");
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("link", { name: "Invite a member" })).toBeNull();
    expect(screen.queryByLabelText("Project role to give")).toBeNull();
  });
});

/** Inviting someone to the project has its own page (rule A, ADR 0265 §4). */
describe("the project's invitation page", () => {
  async function invitePage() {
    await act(async () => {
      render(
        <QueryClientProvider client={client()}>
          <Suspense fallback={null}>
            <InviteProjectMemberPage params={Promise.resolve({ slug: "billing-api" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
  }

  it("invites to the project, then opens its members again", async () => {
    session.me = { email: "lea@acme.dev", memberships: [{ org: "acme", role: "project_owner", project_slug: "billing-api" }] };
    vi.mocked(api.addMember).mockClear();
    push.mockClear();
    await invitePage();
    fireEvent.change(await screen.findByLabelText("Member e-mail"), { target: { value: "new@acme.dev" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    await waitFor(() =>
      expect(api.addMember).toHaveBeenCalledWith("acme", { email: "new@acme.dev", role: "contributor", project_slug: "billing-api" }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/p/billing-api/members"));
  });

  it("is refused to a member who does not manage the project", async () => {
    session.me = { email: "zoe@acme.dev", memberships: [{ org: "acme", role: "contributor", project_slug: "billing-api" }] };
    await invitePage();
    expect(await screen.findByText(/Inviting members of billing-api is for its project owners/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Member e-mail")).toBeNull();
  });
});
