import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectLayout from "@/app/p/[slug]/layout";
import ProjectsPage from "@/app/projects/page";
import { InviteMemberForm } from "@/components/invite-member-form";
import { MemberRoleEditor } from "@/components/member-role-editor";
import { OrgMembersList } from "@/components/org-members-list";
import { ConfidentialCard } from "@/components/project-settings/confidential-card";
import { PeopleSection } from "@/components/project-settings/people-section";
import { api, ApiError } from "@/lib/api";
import { translate } from "@/lib/i18n";
import { canKeepToMembers } from "@/lib/memberships";
import type { Membership, ProjectDto } from "@/lib/types";

/** A project kept to its own members (ADR 0372), as the console shows and changes it. */
type Held = { org: string; role: Membership["role"]; project_slug: string | null };
const session = vi.hoisted(() => ({
  me: { email: "lea@acme.dev", memberships: [] as { org: string; role: Membership["role"]; project_slug: string | null }[] },
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: session.me, orgs: [{ slug: "acme" }] }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/p/payroll",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  redirect: vi.fn(),
}));
vi.mock("@/lib/live", () => ({ useLiveRefresh: () => {}, keyNames: () => [] }));
vi.mock("@/components/project-settings/machine-accounts", () => ({ MachineAccounts: () => null }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      project: vi.fn(),
      updateProject: vi.fn(),
      members: vi.fn(),
      addMember: vi.fn(),
      allProjects: vi.fn(),
      projectReadiness: vi.fn().mockResolvedValue({ items: [] }),
    },
  };
});

const held = (role: Membership["role"], project_slug: string | null = null): Held => ({ org: "acme", role, project_slug });
const M = (email: string, role: string, project_slug: string | null = null, name?: string): Membership =>
  ({ org: "acme", user_id: email, email, role, project_slug, display_name: name ?? null }) as Membership;
const PROJECT = (over: Partial<ProjectDto> = {}) =>
  ({ id: "p1", slug: "payroll", org: "acme", name: "Payroll", status: "active", config: {}, stats: {}, ...over }) as ProjectDto;
const MEMBERSHIPS = [
  M("lea@acme.dev", "project_owner", "payroll", "Lea Martin"),
  M("zoe@acme.dev", "viewer", "payroll"),
  M("zoe@acme.dev", "contributor"),
  M("augustin@acme.dev", "org_admin", null, "Augustin Roy"),
  M("marc@acme.dev", "viewer"),
  M("nina@acme.dev", "member"),
  M("omar@acme.dev", "contributor", "billing"),
];

function wrap(node: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {node}
    </QueryClientProvider>,
  );
}
const toggle = () => screen.findByRole("switch", { name: "Keep this project to its members" });

beforeEach(() => {
  session.me.memberships = [held("project_owner", "payroll"), held("contributor")];
  vi.mocked(api.project).mockReset().mockResolvedValue(PROJECT());
  vi.mocked(api.updateProject).mockReset().mockResolvedValue(PROJECT({ confidential: true }));
  vi.mocked(api.members)
    .mockReset()
    .mockResolvedValue({ items: MEMBERSHIPS, meta: { has_more: false, next_cursor: null } });
  vi.mocked(api.addMember).mockReset().mockResolvedValue({} as never);
  vi.mocked(api.allProjects).mockReset().mockResolvedValue([PROJECT({ slug: "billing", name: "Billing" })]);
});

describe("who may change the mark (ADR 0372 §6)", () => {
  const may = (memberships: Held[], confidential = false) =>
    canKeepToMembers(memberships, "acme", "payroll", confidential);

  it("takes project:write and a role of one's own on the project", () => {
    expect(may([held("project_owner", "payroll")])).toBe(true);
    expect(may([held("viewer", "payroll"), held("org_admin")], true)).toBe(true);
    expect(may([held("contributor", "payroll"), held("project_owner")])).toBe(true);
    expect(may([held("org_admin")])).toBe(false);
    expect(may([held("project_owner")])).toBe(false);
    expect(may([held("contributor", "payroll"), held("contributor")])).toBe(false);
    expect(may([held("project_owner", "billing")])).toBe(false);
    expect(may([{ org: "other", role: "project_owner", project_slug: "payroll" }])).toBe(false);
  });

  it("drops the organisation's project_owner on a confidential project", () => {
    expect(may([held("viewer", "payroll"), held("project_owner")], true)).toBe(false);
  });
});

describe("the switch in a project's settings", () => {
  it("is in the settings' People section", async () => {
    wrap(<PeopleSection slug="payroll" />);
    expect(await toggle()).toBeInTheDocument();
  });

  it("names who keeps access and who loses it before anything changes", async () => {
    wrap(<ConfidentialCard slug="payroll" />);
    const control = await toggle();
    expect(control).not.toBeChecked();
    expect(control).toHaveAccessibleDescription(/a role on the organisation no longer opens it/);
    fireEvent.click(control);
    const dialog = screen.getByTestId("confirmation");
    const keep = await within(dialog).findByRole("list", { name: "Keep access, by their role on this project: 2" });
    expect(within(keep).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Lea Martin (lea@acme.dev)",
      "zoe@acme.dev",
    ]);
    const lose = within(dialog).getByRole("list", {
      name: "Lose access, because they only have a role on the organisation: 2",
    });
    expect(within(lose).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Augustin Roy (augustin@acme.dev)",
      "marc@acme.dev",
    ]);
    expect(dialog).toHaveTextContent("the journal records it");
    expect(api.updateProject).not.toHaveBeenCalled();
    vi.mocked(api.project).mockResolvedValue(PROJECT({ confidential: true }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep to members" }));
    await waitFor(() => expect(api.updateProject).toHaveBeenCalledWith("payroll", { confidential: true }));
    await waitFor(() => expect(screen.getByRole("switch")).toBeChecked());
  });

  it("says who gets it back when it is opened again", async () => {
    vi.mocked(api.project).mockResolvedValue(PROJECT({ confidential: true }));
    session.me.memberships = [held("project_owner", "payroll"), held("viewer")];
    wrap(<ConfidentialCard slug="payroll" />);
    fireEvent.click(await toggle());
    const dialog = screen.getByTestId("confirmation");
    await within(dialog).findByRole("list", { name: "Can open it again, by their role on the organisation: 2" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Open to the organisation" }));
    await waitFor(() => expect(api.updateProject).toHaveBeenCalledWith("payroll", { confidential: false }));
  });

  it("reads every page of the members before it counts them", async () => {
    vi.mocked(api.members)
      .mockReset()
      .mockResolvedValueOnce({ items: [MEMBERSHIPS[0]!], meta: { has_more: true, next_cursor: "c1" } })
      .mockResolvedValueOnce({ items: [MEMBERSHIPS[4]!], meta: { has_more: false, next_cursor: null } });
    wrap(<ConfidentialCard slug="payroll" />);
    fireEvent.click(await toggle());
    expect(await screen.findByRole("list", { name: /^Lose access.*: 1$/ })).toHaveTextContent("marc@acme.dev");
  });

  it("claims no list of who loses it for someone without a role on the organisation", async () => {
    session.me.memberships = [held("project_owner", "payroll")];
    wrap(<ConfidentialCard slug="payroll" />);
    fireEvent.click(await toggle());
    const dialog = screen.getByTestId("confirmation");
    await within(dialog).findByText(/You cannot see who they are/);
    expect(within(dialog).queryByRole("list", { name: /^Lose access/ })).toBeNull();
  });

  it.each([
    [409, "no_role_of_your_own", "give yourself a role on it first"],
    [403, undefined, "You do not have the right to change this"],
    [500, undefined, "The change was not saved."],
  ])("says a refusal (%s) in words", async (status, code, said) => {
    vi.mocked(api.updateProject).mockRejectedValue(new ApiError(status, { detail: "server words", code }));
    wrap(<ConfidentialCard slug="payroll" />);
    fireEvent.click(await toggle());
    const dialog = screen.getByTestId("confirmation");
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep to members" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent(said);
    expect(screen.getByRole("switch")).not.toBeChecked();
  });

  it("is not offered to whoever the API would refuse", async () => {
    session.me.memberships = [held("contributor", "payroll"), held("approver")];
    wrap(<ConfidentialCard slug="payroll" />);
    await waitFor(() => expect(api.project).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByTestId("confidential-card")).toBeNull();
  });

  it("tells whoever may edit the project without a role on it to take one first", async () => {
    session.me.memberships = [held("org_admin")];
    wrap(<ConfidentialCard slug="payroll" />);
    expect(await screen.findByTestId("confidential-card")).toHaveTextContent("give yourself a role on it first");
    expect(screen.queryByRole("switch")).toBeNull();
  });
});

describe("the mark of a confidential project", () => {
  async function header(confidential: boolean) {
    vi.mocked(api.project).mockResolvedValue(PROJECT({ confidential }));
    await act(async () => {
      wrap(
        <Suspense fallback={null}>
          <ProjectLayout params={Promise.resolve({ slug: "payroll" })}>
            <p>content</p>
          </ProjectLayout>
        </Suspense>,
      );
    });
    return (await screen.findByRole("heading", { level: 1, name: /Payroll/ })).closest("header")!;
  }

  it("stands beside the name that heads the page", async () => {
    expect(within(await header(true)).getByTestId("confidential-mark")).toHaveTextContent("Confidential");
  });

  it("is absent from a project the organisation opens", async () => {
    expect(within(await header(false)).queryByTestId("confidential-mark")).toBeNull();
  });

  it("stands beside its name in the projects list, and only there", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([
      PROJECT({ confidential: true }),
      PROJECT({ id: "p2", slug: "billing", name: "Billing" }),
    ]);
    wrap(<ProjectsPage />);
    const row = await screen.findByTestId("project-payroll");
    expect(within(row).getByTestId("confidential-mark")).toHaveTextContent("Confidential");
    expect(within(screen.getByTestId("project-billing")).queryByTestId("confidential-mark")).toBeNull();
  });
});

describe("the members page of the administration (ADR 0372 §3)", () => {
  const panel = () => screen.queryByTestId("confidential-without-role");

  it("names the projects an administrator has no role on, and gives a role once confirmed", async () => {
    session.me = { email: "augustin@acme.dev", memberships: [held("org_admin")] };
    wrap(<OrgMembersList org="acme" canInvite />);
    const section = await screen.findByTestId("confidential-without-role");
    // `billing` is in the administrator's list: only `payroll` is closed to them.
    expect(within(section).getAllByRole("listitem")).toHaveLength(1);
    expect(section).toHaveTextContent("the audit journal records it");
    fireEvent.click(within(section).getByRole("button", { name: "Give yourself a role on payroll" }));
    expect(api.addMember).not.toHaveBeenCalled();
    fireEvent.click(within(section).getByRole("button", { name: "Take the role on payroll" }));
    await waitFor(() =>
      expect(api.addMember).toHaveBeenCalledWith("acme", {
        email: "augustin@acme.dev",
        role: "viewer",
        project_slug: "payroll",
      }),
    );
    expect(await within(panel()!).findByRole("status")).toHaveTextContent("You now have a role on payroll");
  });

  it("says nothing to someone who does not administer the organisation", async () => {
    wrap(<OrgMembersList org="acme" canInvite={false} />);
    await screen.findByTestId("members");
    expect(panel()).toBeNull();
    expect(api.allProjects).not.toHaveBeenCalled();
  });

  it("says nothing when every project with members is in their list", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([PROJECT(), PROJECT({ slug: "billing" })]);
    wrap(<OrgMembersList org="acme" canInvite />);
    await screen.findByTestId("members");
    await waitFor(() => expect(api.allProjects).toHaveBeenCalled());
    await act(async () => {});
    expect(panel()).toBeNull();
  });
});

describe("the role `member` where an organisation role is chosen", () => {
  const HINT = translate("en", "partsB.members.memberRoleHint");

  it("is offered and described on the organisation's invitation", () => {
    wrap(<InviteMemberForm org="acme" onInvited={vi.fn()} onRefused={vi.fn()} />);
    const select = screen.getByLabelText("Role");
    expect(within(select).getByRole("option", { name: "Member, no project" })).toBeInTheDocument();
    expect(select).toHaveAccessibleDescription(HINT);
  });

  it("is neither offered nor described on a project's invitation", () => {
    wrap(<InviteMemberForm org="acme" project="payroll" onInvited={vi.fn()} onRefused={vi.fn()} />);
    expect(screen.queryByRole("option", { name: "Member, no project" })).toBeNull();
    expect(screen.queryByText(HINT)).toBeNull();
  });

  it("is offered and described on a member's page", () => {
    const current = { role: "viewer" as const, providerRole: null };
    wrap(<MemberRoleEditor org="acme" userId="u" email="nina@acme.dev" isSelf={false} {...current} />);
    const select = screen.getByRole("combobox", { name: "Role of nina@acme.dev" });
    expect(within(select).getByRole("option", { name: "Member, no project" })).toBeInTheDocument();
    expect(select).toHaveAccessibleDescription(HINT);
  });
});
