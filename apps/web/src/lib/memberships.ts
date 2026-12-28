// SPDX-License-Identifier: Apache-2.0
import { neutralRole, type Role } from "@/lib/roles";
import type { Edition, Membership } from "@/lib/types";

/** One line of "your roles": a scope and the role held there. */
export interface MembershipLine {
  scope: string;
  role: Role;
}

/** The lines of one organisation; `org` is null when the heading would only repeat the one organisation. */
export interface MembershipGroup {
  org: string | null;
  lines: MembershipLine[];
}

/**
 * True when the instance may hold several organisations. An edition not read yet counts as
 * multi-organisation: "platform" is never claimed before it is proven (S40-07).
 */
export function isMultiOrg(edition: Pick<Edition, "features"> | undefined): boolean {
  if (!edition) return true;
  return (edition.features ?? []).includes("multi_org");
}

/**
 * The signed-in person's roles by scope, so that the organisation slug is not repeated on every line.
 * Community edition (one organisation, whose administrator administers the instance): `platform`
 * and `project/<slug>` in a single group. Multi-organisation: one group per organisation, the
 * organisation-level line reading `organisation` (an organisation administrator is not a platform one).
 */
export function membershipGroups(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  options: { multiOrg: boolean; currentOrg: string },
): MembershipGroup[] {
  const { multiOrg, currentOrg } = options;
  const orgLabel = multiOrg ? "organisation" : "platform";
  const orgs = multiOrg
    ? [...new Set(memberships.map((m) => m.org))].sort(
        (a, b) => Number(b === currentOrg) - Number(a === currentOrg) || a.localeCompare(b),
      )
    : [currentOrg];
  const groups = orgs.map((org): MembershipGroup => {
    const own = memberships.filter((m) => m.org === org);
    const orgLines = own
      .filter((m) => !m.project_slug)
      .map((m): MembershipLine => ({ scope: orgLabel, role: neutralRole(m.role) }));
    const projectLines = own
      .filter((m) => m.project_slug)
      .sort((a, b) => (a.project_slug as string).localeCompare(b.project_slug as string))
      .map((m): MembershipLine => ({ scope: `project/${m.project_slug}`, role: neutralRole(m.role) }));
    return { org: multiOrg ? org : null, lines: [...orgLines, ...projectLines] };
  });
  return groups.filter((group) => group.lines.length > 0);
}

/**
 * Whether the person may control the work items of a project — pause, stop, change their workflow:
 * the API's `item:control`, held by every role but `viewer`, on the organisation or on the project
 * (`Principal.permissions` adds the organisation role to the project's). The API stays the judge.
 */
export function canControlItems(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
  project: string,
): boolean {
  return memberships.some((m) => m.org === org && m.role !== "viewer" && m.role !== "member" && (!m.project_slug || m.project_slug === project));
}

/**
 * Whether the person may manage a project's members and applications: the API's `member:manage`, held by
 * an organisation administrator, and by a project owner on the organisation or on that project. The API
 * stays the judge; this only says, before a click, why a gesture will be refused.
 */
export function canManageMembers(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
  project: string,
): boolean {
  return memberships.some(
    (m) =>
      m.org === org &&
      (m.role === "org_admin" || (m.role === "project_owner" && (!m.project_slug || m.project_slug === project))),
  );
}

/**
 * Whether the person writes a project's skills (ADR 0362 §1): its `project_owner`, or an organisation
 * administrator. The API stays the judge; this only decides whether "New skill" is offered.
 */
export const canWriteProjectSkills = canManageMembers;

/**
 * Whether the person manages the organisation's outposts: the API's `outpost:manage`, which the
 * organisation's administrator holds and no other role does. The API stays the judge; this only decides
 * whether the administration lists the page.
 */
export function canManageOutposts(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
): boolean {
  return memberships.some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
}

/**
 * Whether the person may reassign a waiting human request (ADR 0153): the organisation's
 * administrator only. The API stays the judge; this only decides whether the ticket offers the gesture.
 */
export function canReassignRequests(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
): boolean {
  return memberships.some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
}

/**
 * Whether the person writes the organisation's groups: the API's `group:manage` (ADR 0160), the
 * organisation administrator's. Every member reads them; the API stays the judge.
 */
export function canManageGroups(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
): boolean {
  return memberships.some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
}

/**
 * Whether the person administers the organisation's connectors (the API's `tools:grant`, the organisation
 * administrator's): who may see which members set their own secret for a connector, and delete one (ADR 0278).
 * The API stays the judge.
 */
export function canAdministerConnectors(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
): boolean {
  return memberships.some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
}

/** Whether the person holds a role of their own on the project, whatever their role on the organisation. */
export function hasProjectRole(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
  project: string,
): boolean {
  return memberships.some((m) => m.org === org && m.project_slug === project);
}

/**
 * The API's `project:write` on one project (`Principal.permissions`): `project_owner` on the project, or an
 * organisation administrator, or a `project_owner` of the organisation unless the project is confidential, where
 * that organisation role adds nothing (ADR 0372). The API stays the judge.
 */
export function canWriteProject(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
  project: string,
  confidential: boolean,
): boolean {
  return memberships.some((m) => {
    if (m.org !== org) return false;
    if (m.project_slug) return m.project_slug === project && m.role === "project_owner";
    return m.role === "org_admin" || (!confidential && m.role === "project_owner");
  });
}

/**
 * Whether the person may keep a project to its members, or open it again (ADR 0372 §6): `project:write`, and a
 * role of their own on the project.
 */
export function canKeepToMembers(
  memberships: Array<Pick<Membership, "org" | "project_slug" | "role">>,
  org: string,
  project: string,
  confidential: boolean,
): boolean {
  return (
    hasProjectRole(memberships, org, project) &&
    canWriteProject(memberships, org, project, confidential)
  );
}
