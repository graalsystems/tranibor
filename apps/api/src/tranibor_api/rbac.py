# SPDX-License-Identifier: Apache-2.0
"""RBAC: six roles, an explicit permission matrix (`contributor` and `approver` since ADR 0181 C1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from tranibor_contracts import Role


class Permission(StrEnum):
    PROJECT_READ = "project:read"
    PROJECT_WRITE = "project:write"
    PROJECT_CREATE = "project:create"
    #: Erase a project for good (ADR 0313): the organisation administrator.
    PROJECT_DELETE = "project:delete"
    #: Retire a project, its history kept (ADR 0382): its owner, and the organisation administrator.
    PROJECT_ARCHIVE = "project:archive"
    CONNECTOR_WRITE = "connector:write"
    WORKFLOW_WRITE = "workflow:write"
    POLICY_WRITE = "policy:write"
    MODELS_WRITE = "models:write"
    ITEM_DECIDE = "item:decide"
    ITEM_CONTROL = "item:control"
    RUN_REPLAY = "run:replay"
    FINDING_TRIAGE = "finding:triage"
    MEMORY_WRITE = "memory:write"
    MEMBER_MANAGE = "member:manage"
    #: List who belongs to the organisation (S26-04): every role, but only where it holds.
    MEMBER_READ = "member:read"
    #: Change the groups of a project, hence what the catalogue opens to it (ADR 0014, second
    #: lock). The organisation administrator alone: a project chooses what it uses, it does not
    #: choose what it is entitled to.
    TOOLS_GRANT = "tools:grant"
    PLATFORM_ADMIN = "platform:admin"
    AUDIT_READ = "audit:read"
    #: Create an agent, publish its versions, suspend or revoke it (ADR 0033): the organisation
    #: administrator. A project only pins an existing version.
    AGENT_MANAGE = "agent:manage"
    #: Import a skill from a repository of the organisation's allowlist (S32-05, ADR 0050): a project
    #: owner may, since the allowlist is what the administrator decided to trust. Another source,
    #: or a new version of an existing skill, still needs `agent:manage`.
    SKILL_IMPORT = "skill:import"
    #: Create and keep a personal agent (S39-09, ADR 0061): every role that does work — a viewer-only
    #: member has none. Whoever holds it in the organisation or in any of its projects may.
    AGENT_CREATE_PERSONAL = "agent:create_personal"
    #: Create, publish and manage the agents that belong to ONE project (S39-09, ADR 0061), checked
    #: against that project. `agent:manage` keeps its meaning: organisation and common agents.
    AGENT_PROJECT_MANAGE = "agent:project_manage"
    #: Enable, disable and price the models of the organisation's catalogue, choose its mode and
    #: its tiers (S39-07, ADR 0060): what the organisation lets its agents use.
    MODEL_CATALOGUE_MANAGE = "model:catalogue:manage"
    #: Assistants (S63-15, ADR 0133 point 5). `manage` and `audit` are held through the organisation role
    #: (the administrator) and, per installation, through its owner groups; `use` is held only through the
    #: audience groups, so no organisation role carries it. `services.assistant_access` decides.
    ASSISTANT_MANAGE = "assistant:manage"
    ASSISTANT_USE = "assistant:use"
    ASSISTANT_AUDIT = "assistant:audit"
    #: Create an outpost, issue its enrolment tokens, approve, pause and revoke (ADR 0147 §4): the
    #: organisation administrator, whose role holds every permission. No other role carries it.
    OUTPOST_MANAGE = "outpost:manage"
    #: Create, edit and delete the organisation's groups and choose who is in them (ADR 0160): the
    #: organisation administrator. Every member of the organisation reads them.
    GROUP_MANAGE = "group:manage"
    #: Take a declared demonstration history into a project (ADR 0216): the organisation administrator,
    #: on an instance that opted in; no other role carries it.
    DEMO_HISTORY_IMPORT = "demo_history:import"
    #: The apps of an organisation (ADR 0391-0396): its customers, their people, versions and data. The
    #: organisation administrator; no other role carries it.
    APP_MANAGE = "app:manage"


#: What anybody holds, at most, on a project that is one person's own app (ADR 0401): read it, and act on
#: its work. Nobody changes its workflows, policy, connectors, agents, members or memory there, its person
#: and an administrator included: the app's version says what it does.
PERSONAL_APP_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.PROJECT_READ,
        Permission.MEMBER_READ,
        Permission.ITEM_DECIDE,
        Permission.ITEM_CONTROL,
        Permission.AUDIT_READ,
    }
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    # Belongs to the organisation and to no team project (ADR 0372): their own space and discussions, which
    # `space_owner` and the audiences give, and whatever a role on a project opens. Held on the organisation
    # only; without `project:read`, so it opens no project.
    Role.MEMBER: frozenset({Permission.MEMBER_READ, Permission.AGENT_CREATE_PERSONAL}),
    Role.VIEWER: frozenset({Permission.PROJECT_READ, Permission.MEMBER_READ}),
    Role.CONTRIBUTOR: frozenset(
        {
            Permission.PROJECT_READ,
            Permission.MEMBER_READ,
            Permission.ITEM_DECIDE,
            Permission.ITEM_CONTROL,
            Permission.RUN_REPLAY,
            Permission.FINDING_TRIAGE,
            Permission.AGENT_CREATE_PERSONAL,
        }
    ),
    Role.APPROVER: frozenset(
        {
            Permission.PROJECT_READ,
            Permission.MEMBER_READ,
            Permission.ITEM_DECIDE,
            Permission.ITEM_CONTROL,
            Permission.RUN_REPLAY,
            Permission.FINDING_TRIAGE,
            Permission.AGENT_CREATE_PERSONAL,
        }
    ),
    Role.PROJECT_OWNER: frozenset(
        {
            Permission.PROJECT_READ,
            Permission.MEMBER_READ,
            Permission.PROJECT_WRITE,
            Permission.PROJECT_ARCHIVE,
            Permission.CONNECTOR_WRITE,
            Permission.WORKFLOW_WRITE,
            Permission.POLICY_WRITE,
            Permission.MODELS_WRITE,
            Permission.ITEM_DECIDE,
            Permission.ITEM_CONTROL,
            Permission.RUN_REPLAY,
            Permission.FINDING_TRIAGE,
            Permission.MEMORY_WRITE,
            Permission.MEMBER_MANAGE,
            Permission.AUDIT_READ,
            Permission.SKILL_IMPORT,
            Permission.AGENT_CREATE_PERSONAL,
            Permission.AGENT_PROJECT_MANAGE,
        }
    ),
    Role.ORG_ADMIN: frozenset(Permission) - {Permission.ASSISTANT_USE},
    # A member in their own space (ADR 0348 §4, S105-04), whatever their organisation role: an organisation
    # viewer holds all of it there, an organisation administrator nothing more. `services.spaces` gives it to
    # the principal for its own space only (`Principal.spaces`); no membership holds it (`addMember` refuses
    # it). What runs in the person's name (schedules, task subscriptions, event rules) is theirs by its
    # `owner_user_id`, not by a permission; whether they may spend there is the organisation's space policy.
    Role.SPACE_OWNER: frozenset(
        {
            # Read the space: its work items, runs, actions, policy, live events, and its spend.
            Permission.PROJECT_READ,
            # Control its work items: file one, pause, resume, stop, move, change its fields, hand it files,
            # propose a governed action.
            Permission.ITEM_CONTROL,
            # Answer what its work items ask of a person, and decide its governed actions.
            Permission.ITEM_DECIDE,
            # Publish a workflow into it (the MCP door's `save_workflow`); never its default (`capabilities`).
            Permission.WORKFLOW_WRITE,
        }
    ),
}

#: How much a role may decide, from the narrowest. `space_owner` has no rank: it is held in one's own space
#: only, never compared with a membership's role (ADR 0348 §4); what a space's rule asks of a rank, its owner
#: meets as a project's owner (`services.actions.rank`).
_RANK = {Role.VIEWER: 0, Role.CONTRIBUTOR: 1, Role.APPROVER: 2, Role.PROJECT_OWNER: 3, Role.ORG_ADMIN: 4}


def rank_of(role: Role | str | None) -> int:
    """The rank of a role; -1 for none, an unknown value or a role without a rank."""
    if role is None:
        return -1
    try:
        return _RANK.get(Role(role), -1)
    except ValueError:
        return -1


#: The principal kind of an outpost's instance (ADR 0147 §3): what a request signed with an instance's
#: key resolves to, at the outposts' door and nowhere else.
OUTPOST = "outpost"


@dataclass(slots=True)
class Principal:
    """The identity that acts: a human, an API token, the system, or an outpost's instance."""

    user_id: str
    email: str
    display_name: str = ""
    kind: str = "user"
    org_roles: dict[str, Role] = field(default_factory=dict)
    #: Keyed by `org/slug`, NEVER by slug alone: two organisations may have a project of the same
    #: name (`UniqueConstraint(org_id, slug)`), and a role on `a/billing` gave the same role on
    #: `b/billing`, a tenant crossing (inventory of 2026-09-24).
    project_roles: dict[str, Role] = field(default_factory=dict)
    groups: list[str] = field(default_factory=list)
    #: The principal's own space in each organisation it is a member of, `org → slug` (ADR 0348 §4): where it
    #: holds `space_owner`, given by `services.spaces` and never by a membership row. Nobody holds a role in
    #: another person's space, so a space's slug that is not here gives no role (`role_for`).
    spaces: dict[str, str] = field(default_factory=dict)
    #: The organisations whose administrator lets every member create a project (ADR 0382): there, a person
    #: with a role in the organisation holds `project:create`, on the organisation and never on a project.
    creates_projects_in: frozenset[str] = frozenset()
    #: The confidential projects of its organisations, `org/slug → project id` (ADR 0372): there, only a
    #: role on the project counts. Every builder of a principal that carries a role fills it
    #: (`services.confidential.of_projects`).
    confidential: dict[str, str] = field(default_factory=dict)
    #: The projects of its organisations that are one person's own app, `org/slug` (ADR 0401): at most
    #: `PERSONAL_APP_PERMISSIONS` there.
    personal_apps: frozenset[str] = frozenset()
    #: When the human authenticated (epoch seconds), read from the session. `None` for an API token
    #: or a session older than 0.10.0: a gate that demands a recent authentication treats them as
    #: too old.
    authenticated_at: int | None = None
    #: The browser session the request came with (ADR 0130), `None` for an API token or a cookie
    #: opened before sessions were recorded: what My account calls "this session".
    session_id: str | None = None
    #: What proved the identity: `cookie` (the console), `frame` (the embedded component's token),
    #: `surface` (a developer surface's session, ADR 0154 §6) or `api_token`; empty for a principal built
    #: any other way (a door's token, a machine, a run). A decision asks for one of the first three (§7).
    credential: str = ""
    #: A personal installation's door the session's cookie was issued on (`loopback` or `relay`, ADR 0242 §5):
    #: what a step-up names as the way to authenticate again (`freshness.reauth_for`). `None` elsewhere.
    door: str | None = None

    def role_for(self, org: str, project_slug: str | None = None) -> Role | None:
        if project_slug:
            if self.spaces.get(org) == project_slug:
                return Role.SPACE_OWNER
            role = self.project_roles.get(f"{org}/{project_slug}")
            if role is not None:
                return role
            from .services.spaces import is_reserved_slug  # `services` imports this module: read on use

            if is_reserved_slug(project_slug):
                # Another person's space: the organisation role does not reach it (ADR 0348 §4), as row-level
                # security does not show it.
                return None
            if f"{org}/{project_slug}" in self.confidential:
                return None
            if self.org_roles.get(org) is Role.MEMBER:
                # `member` belongs to the organisation and to no team project (ADR 0372).
                return None
        return self.org_roles.get(org)

    def permissions(self, org: str, project_slug: str | None = None) -> frozenset[Permission]:
        if self.kind == OUTPOST:
            # An outpost executes what the platform already decided and starts nothing (ADR 0147 §3):
            # whatever roles a later change might hand it, it holds no permission.
            return frozenset()
        role = self.role_for(org, project_slug)
        if role is None:
            return frozenset()
        if role is Role.SPACE_OWNER:
            # The space's own set, never widened by the organisation role (ADR 0348 §4).
            return ROLE_PERMISSIONS[Role.SPACE_OWNER]
        base = set(ROLE_PERMISSIONS.get(role, frozenset()))
        org_role = self.org_roles.get(org)
        if f"{org}/{project_slug}" in self.confidential and org_role is not Role.ORG_ADMIN:
            # A member of a confidential project has that role's rights there; the organisation role adds
            # nothing, but an administrator who is a member stays one (ADR 0372 §2).
            org_role = None
        if org_role is not None and org_role != role:
            base |= set(ROLE_PERMISSIONS.get(org_role, frozenset()))
        if f"{org}/{project_slug}" in self.personal_apps:
            base &= PERSONAL_APP_PERMISSIONS
        if project_slug is None and self.kind == "user" and org in self.creates_projects_in:
            base.add(Permission.PROJECT_CREATE)
        return frozenset(base)

    def can(self, permission: Permission, org: str, project_slug: str | None = None) -> bool:
        return permission in self.permissions(org, project_slug)

    def is_platform_admin(self) -> bool:
        return self.kind != OUTPOST and any(role == Role.ORG_ADMIN for role in self.org_roles.values())


SYSTEM = Principal(user_id="system", email="system@choregos", display_name="Tranibor", kind="system")


def outpost_principal(*, outpost_id: str, instance_id: str, display_name: str = "") -> Principal:
    """The principal of one instance of one outpost (ADR 0147 §3): no membership and no role, so no
    permission. It is not a user row and holds no session, no API token and no OAuth token, which is
    all the REST API, the MCP door and the A2A door accept. Only the outposts' door builds one, once
    it has verified the instance's signature (ADR 0148 §4)."""
    return Principal(
        user_id=f"outpost:{outpost_id}:{instance_id}",
        email="",
        display_name=display_name or f"outpost instance {instance_id}",
        kind=OUTPOST,
    )
