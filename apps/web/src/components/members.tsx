// SPDX-License-Identifier: Apache-2.0
"use client";

import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { ROLES, neutralRole, type Role } from "@/lib/roles";
import type { Membership } from "@/lib/types";

export { ROLES, neutralRole, type Role };

/** The roles a project row may carry: `org_admin` and `member` are the organisation's (the API refuses them). */
export const PROJECT_ROLES: readonly Role[] = ROLES.filter(
  (role) => role !== "org_admin" && role !== "member",
);

/** The message key of each role's label (ADR 0241): translated at render. */
export const ROLE_LABEL_KEYS: Record<Role, MessageKey> = {
  member: "partsB.members.role.member",
  viewer: "partsB.members.role.viewer",
  contributor: "partsB.members.role.contributor",
  approver: "partsB.members.role.approver",
  project_owner: "partsB.members.role.projectOwner",
  org_admin: "partsB.members.role.orgAdmin",
};

/** The roles' labels in English, for the pages not translated yet. */
export const ROLE_LABELS: Record<Role, string> = Object.fromEntries(
  ROLES.map((role) => [role, translate("en", ROLE_LABEL_KEYS[role])]),
) as Record<Role, string>;

const english: Translate = (key, values) => translate("en", key, values);

/** The label of a role, under either of its spellings. */
export function roleLabel(role: string, t: Translate = english): string {
  const key = ROLE_LABEL_KEYS[neutralRole(role)];
  return key ? t(key) : role;
}

export function rank(role: string): number {
  return ROLES.indexOf(neutralRole(role));
}

/** One person of the organisation: their organisation role, and their project roles. */
export interface Person {
  userId: string;
  email: string;
  orgRole: Role | null;
  projects: { slug: string; role: Role }[];
  /** As the identity provider last said (OR-1204-14); absent before the first sign-in. */
  givenName?: string | null;
  familyName?: string | null;
  displayName?: string | null;
  /** For an administrator only: the last sign-in, and whether the person ever signed in. */
  lastLoginAt?: string | null;
  active?: boolean | null;
}

/** The organisation's memberships, one row per person (S30-06): a person appears once. */
export function peopleOf(memberships: Membership[]): Person[] {
  const people = new Map<string, Person>();
  for (const m of memberships) {
    const key = m.user_id ?? m.email ?? "?";
    const person = people.get(key) ?? {
      userId: m.user_id ?? "",
      email: m.email ?? key,
      orgRole: null,
      projects: [],
      givenName: m.given_name ?? null,
      familyName: m.family_name ?? null,
      displayName: m.display_name ?? null,
      lastLoginAt: m.last_login_at ?? null,
      active: m.active ?? null,
    };
    if (m.project_slug)
      person.projects.push({ slug: m.project_slug, role: neutralRole(m.role) });
    else person.orgRole = neutralRole(m.role);
    people.set(key, person);
  }
  return [...people.values()]
    .map((p) => ({
      ...p,
      projects: p.projects.sort((a, b) => a.slug.localeCompare(b.slug)),
    }))
    .sort((a, b) => a.email.localeCompare(b.email));
}

/**
 * What RBAC does, said where roles are given (S30-06, `rbac.py`): a project role adds to the
 * organisation role; it never takes anything away. Restricting someone on one project is an RBAC
 * change, not something this screen can do.
 */
export function AdditiveRolesNote() {
  const { t } = useMessages();
  return (
    <p
      className="max-w-3xl text-sm text-ink-muted"
      data-testid="additive-roles"
    >
      {t("partsB.members.additiveRoles")}
    </p>
  );
}
